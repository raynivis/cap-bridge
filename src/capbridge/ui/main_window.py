from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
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

_AUDIO_HEALTH_CHECK_MS = 2000
_STATS_REFRESH_MS = 500


class MainWindow(QMainWindow):
    def __init__(self, camera, preset, audio_input, audio_output) -> None:
        super().__init__()
        self.setWindowTitle("CapBridge")
        self.resize(1120, 720)

        self._camera = camera
        self._preset = preset
        self._audio_input = audio_input
        self._audio_output = audio_output

        self._settings = config.load_settings()
        self._video_worker: VideoWorker | None = None
        self._audio_engine: AudioEngine | None = None
        self._last_capture_fps = 0.0

        self.video_label = QLabel("Sem sinal de vídeo.")
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setStyleSheet("background-color: black; color: white;")
        self.video_label.setMinimumSize(640, 360)

        self.stats_label = QLabel()
        self.stats_label.setStyleSheet(
            "background-color: rgba(0, 0, 0, 160); color: #0f0; font-family: Consolas, monospace; padding: 4px;"
        )
        self.stats_label.setParent(self.video_label)
        self.stats_label.move(8, 8)
        self.stats_label.hide()

        # Erros de verdade aparecem aqui, sobre a própria tela de vídeo —
        # nunca na barra de controles, que só mostra volume/dispositivos/etc.
        self.notification_label = QLabel()
        self.notification_label.setStyleSheet(
            "background-color: rgba(120, 0, 0, 200); color: white; padding: 8px; font-weight: bold;"
        )
        self.notification_label.setParent(self.video_label)
        self.notification_label.hide()

        self.mute_checkbox = QCheckBox("Mudo")
        self.mute_checkbox.setChecked(self._settings.muted)
        self.mute_checkbox.toggled.connect(self._on_mute_toggled)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(int(self._settings.volume * 100))
        self.volume_slider.valueChanged.connect(self._on_volume_changed)

        self.delay_slider = QSlider(Qt.Orientation.Horizontal)
        self.delay_slider.setRange(0, 500)
        self.delay_slider.setSingleStep(5)
        self.delay_slider.setValue(int(self._settings.delay_ms))
        self.delay_slider.valueChanged.connect(self._on_delay_changed)
        self.delay_label = QLabel(f"{self.delay_slider.value()} ms")

        self.devices_button = QPushButton("Dispositivos…")
        self.devices_button.clicked.connect(self.open_settings_dialog)

        self.fullscreen_button = QPushButton("Tela cheia (F11)")
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Volume:"))
        controls.addWidget(self.volume_slider)
        controls.addWidget(self.mute_checkbox)
        controls.addSpacing(12)
        controls.addWidget(QLabel("Atraso áudio:"))
        controls.addWidget(self.delay_slider)
        controls.addWidget(self.delay_label)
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
        QShortcut(QKeySequence(Qt.Key.Key_F3), self, activated=self._toggle_stats_overlay)
        QShortcut(QKeySequence(Qt.Key.Key_BracketLeft), self, activated=lambda: self.delay_slider.setValue(self.delay_slider.value() - 5))
        QShortcut(QKeySequence(Qt.Key.Key_BracketRight), self, activated=lambda: self.delay_slider.setValue(self.delay_slider.value() + 5))

        self._audio_health_timer = QTimer(self)
        self._audio_health_timer.timeout.connect(self._check_audio_health)
        self._audio_health_timer.start(_AUDIO_HEALTH_CHECK_MS)

        self._stats_timer = QTimer(self)
        self._stats_timer.timeout.connect(self._refresh_stats_overlay)
        self._stats_timer.start(_STATS_REFRESH_MS)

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
            name=self._camera.name,
            vid=self._camera.vid,
            pid=self._camera.pid,
        )
        self._video_worker.frame_ready.connect(self._on_frame)
        self._video_worker.error.connect(self._on_video_error)
        self._video_worker.connected.connect(self._on_video_connected)
        self._video_worker.fps_measured.connect(self._on_fps_measured)
        self._video_worker.start()

        channels = max(1, min(self._audio_input.max_input_channels, self._audio_output.max_output_channels, 2))
        self._audio_engine = AudioEngine(
            input_device=self._audio_input.index,
            output_device=self._audio_output.index,
            samplerate=int(self._audio_input.default_samplerate),
            channels=channels,
            target_delay_ms=self.delay_slider.value(),
            input_device_name=self._audio_input.name,
            output_device_name=self._audio_output.name,
        )
        self._audio_engine.volume = self.volume_slider.value() / 100
        self._audio_engine.muted = self.mute_checkbox.isChecked()
        self._start_audio_engine()

    def _start_audio_engine(self) -> None:
        if self._audio_engine is None:
            return
        try:
            self._audio_engine.start()
        except Exception as exc:  # erro de dispositivo/formato de áudio
            self._show_notification(f"Falha ao iniciar áudio: {exc}")

    def _stop_pipeline(self) -> None:
        if self._video_worker is not None:
            self._video_worker.stop()
            self._video_worker = None
        if self._audio_engine is not None:
            self._audio_engine.stop()
            self._audio_engine = None

    def _check_audio_health(self) -> None:
        if self._audio_engine is None:
            return
        if not self._audio_engine.is_active():
            self._audio_engine.stop()
            self._start_audio_engine()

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

    def _on_video_connected(self, connected: bool) -> None:
        if not connected:
            self.video_label.setPixmap(QPixmap())
            self.video_label.setText("Placa desconectada — tentando reconectar…")

    def _on_fps_measured(self, fps: float) -> None:
        self._last_capture_fps = fps

    def _show_notification(self, text: str, ms: int = 6000) -> None:
        self.notification_label.setText(text)
        self.notification_label.adjustSize()
        x = max(0, (self.video_label.width() - self.notification_label.width()) // 2)
        self.notification_label.move(x, 16)
        self.notification_label.show()
        QTimer.singleShot(ms, self.notification_label.hide)

    def _on_mute_toggled(self, checked: bool) -> None:
        if self._audio_engine is not None:
            self._audio_engine.muted = checked

    def _on_volume_changed(self, value: int) -> None:
        if self._audio_engine is not None:
            self._audio_engine.volume = value / 100

    def _on_delay_changed(self, value: int) -> None:
        self.delay_label.setText(f"{value} ms")
        if self._audio_engine is not None:
            self._audio_engine.set_target_delay_ms(value)

    def _toggle_stats_overlay(self) -> None:
        self.stats_label.setVisible(not self.stats_label.isVisible())

    def _refresh_stats_overlay(self) -> None:
        if not self.stats_label.isVisible():
            return
        if self._audio_engine is not None:
            target = self._audio_engine.target_delay_frames
            level = self._audio_engine.buffer_level
            buffer_ms = level / max(1, int(self._audio_input.default_samplerate)) * 1000
            target_ms = target / max(1, int(self._audio_input.default_samplerate)) * 1000
            underruns = self._audio_engine.stats.underruns
            overruns = self._audio_engine.stats.overruns
            audio_line = (
                f"buffer áudio: {buffer_ms:.0f} ms (alvo {target_ms:.0f} ms)  "
                f"underruns={underruns} overruns={overruns}"
            )
        else:
            audio_line = "áudio: não iniciado"
        self.stats_label.setText(f"fps captura: {self._last_capture_fps:.1f}\n{audio_line}")
        self.stats_label.adjustSize()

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
            camera_name=self._camera.name,
            camera_vid=self._camera.vid,
            camera_pid=self._camera.pid,
            video_preset_label=self._preset["label"],
            audio_input_index=self._audio_input.index,
            audio_input_name=self._audio_input.name,
            audio_output_index=self._audio_output.index,
            audio_output_name=self._audio_output.name,
            volume=self.volume_slider.value() / 100,
            muted=self.mute_checkbox.isChecked(),
            delay_ms=self.delay_slider.value(),
        )
