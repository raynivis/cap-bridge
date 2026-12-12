from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from capbridge import config
from capbridge.audio import AudioEngine
from capbridge.ui.settings_dialog import SettingsDialog
from capbridge.video import VideoWorker


class MainWindow(QMainWindow):
    def __init__(self, camera, preset, audio_input, audio_output) -> None:
        super().__init__()
        self.setWindowTitle("CapBridge")
        self.resize(1120, 680)

        self._camera = camera
        self._preset = preset
        self._audio_input = audio_input
        self._audio_output = audio_output

        self._settings = config.load_settings()
        self._video_worker: VideoWorker | None = None
        self._audio_engine: AudioEngine | None = None

        self.video_label = QLabel("Sem sinal de vídeo.")
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setStyleSheet("background-color: black; color: white;")
        self.video_label.setMinimumSize(640, 360)

        self.mute_checkbox = QCheckBox("Mudo")
        self.mute_checkbox.setChecked(self._settings.muted)
        self.mute_checkbox.toggled.connect(self._on_mute_toggled)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(int(self._settings.volume * 100))
        self.volume_slider.valueChanged.connect(self._on_volume_changed)

        self.devices_button = QPushButton("Dispositivos…")
        self.devices_button.clicked.connect(self.open_settings_dialog)

        self.fullscreen_button = QPushButton("Tela cheia (F11)")
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Volume:"))
        controls.addWidget(self.volume_slider)
        controls.addWidget(self.mute_checkbox)
        controls.addStretch()
        controls.addWidget(self.devices_button)
        controls.addWidget(self.fullscreen_button)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.video_label, 1)
        layout.addLayout(controls)
        self.setCentralWidget(central)

        QShortcut(QKeySequence(Qt.Key.Key_F11), self, activated=self.toggle_fullscreen)
        QShortcut(QKeySequence(Qt.Key.Key_M), self, activated=self.mute_checkbox.toggle)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._exit_fullscreen)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._video_worker is None and self._audio_engine is None:
            self._start_pipeline()

    def closeEvent(self, event) -> None:
        self._stop_pipeline()
        config.save_settings(self._current_settings_snapshot())
        super().closeEvent(event)

    def _start_pipeline(self) -> None:
        self.video_label.setText("Abrindo câmera…")

        self._video_worker = VideoWorker(
            camera_index=self._camera.index,
            backend=self._camera.backend,
            fourcc=self._preset["fourcc"],
            width=self._preset["width"],
            height=self._preset["height"],
            fps=self._preset["fps"],
        )
        self._video_worker.frame_ready.connect(self._on_frame)
        self._video_worker.error.connect(self._on_video_error)
        self._video_worker.start()

        channels = max(1, min(self._audio_input.max_input_channels, self._audio_output.max_output_channels, 2))
        self._audio_engine = AudioEngine(
            input_device=self._audio_input.index,
            output_device=self._audio_output.index,
            samplerate=int(self._audio_input.default_samplerate),
            channels=channels,
        )
        self._audio_engine.volume = self.volume_slider.value() / 100
        self._audio_engine.muted = self.mute_checkbox.isChecked()
        try:
            self._audio_engine.start()
        except Exception as exc:  # erro de dispositivo/formato de áudio
            self._audio_engine = None
            self.statusBar().showMessage(f"Falha ao iniciar áudio: {exc}", 10000)

    def _stop_pipeline(self) -> None:
        if self._video_worker is not None:
            self._video_worker.stop()
            self._video_worker = None
        if self._audio_engine is not None:
            self._audio_engine.stop()
            self._audio_engine = None

    def _on_frame(self, image: QImage) -> None:
        pixmap = QPixmap.fromImage(image)
        self.video_label.setPixmap(
            pixmap.scaled(
                self.video_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _on_video_error(self, message: str) -> None:
        self.video_label.setText(message)

    def _on_mute_toggled(self, checked: bool) -> None:
        if self._audio_engine is not None:
            self._audio_engine.muted = checked

    def _on_volume_changed(self, value: int) -> None:
        if self._audio_engine is not None:
            self._audio_engine.volume = value / 100

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _exit_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()

    def open_settings_dialog(self) -> None:
        dialog = SettingsDialog(self)
        dialog.select_by_settings(self._current_settings_snapshot())
        if dialog.exec() != SettingsDialog.DialogCode.Accepted:
            return

        self._stop_pipeline()
        self._camera = dialog.selected_camera()
        self._preset = dialog.selected_preset()
        self._audio_input = dialog.selected_audio_input()
        self._audio_output = dialog.selected_audio_output()
        self._start_pipeline()

    def _current_settings_snapshot(self) -> config.Settings:
        return config.Settings(
            camera_index=self._camera.index,
            camera_backend_name=self._camera.backend_name,
            video_preset_label=self._preset["label"],
            audio_input_index=self._audio_input.index,
            audio_output_index=self._audio_output.index,
            volume=self.volume_slider.value() / 100,
            muted=self.mute_checkbox.isChecked(),
        )
