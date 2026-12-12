"""Tela inicial: escolha manual de câmera, formato e dispositivos de áudio."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)

from capbridge import config
from capbridge.devices import (
    VIDEO_PRESETS,
    list_audio_input_options,
    list_audio_output_options,
    list_camera_options,
)


class SettingsDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("CapBridge — dispositivos")
        self.resize(480, 260)

        self.camera_options = list_camera_options()
        self.audio_input_options = list_audio_input_options()
        self.audio_output_options = list_audio_output_options()

        self.camera_combo = QComboBox()
        self.camera_combo.addItems([opt.label for opt in self.camera_options])

        self.preset_combo = QComboBox()
        self.preset_combo.addItems([preset["label"] for preset in VIDEO_PRESETS])

        self.audio_input_combo = QComboBox()
        self.audio_input_combo.addItems([opt.label for opt in self.audio_input_options])

        self.audio_output_combo = QComboBox()
        self.audio_output_combo.addItems([opt.label for opt in self.audio_output_options])

        form = QFormLayout()
        form.addRow("Câmera (placa de captura):", self.camera_combo)
        form.addRow("Formato/resolução:", self.preset_combo)
        form.addRow("Entrada de áudio:", self.audio_input_combo)
        form.addRow("Saída de áudio:", self.audio_output_combo)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        info = QLabel(
            "Escolha a câmera e os dispositivos de áudio da sua placa de captura.\n"
            "Se a imagem ou o som não ficarem bons, teste outro formato na lista —\n"
            "placas genéricas variam bastante entre si."
        )
        info.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(info)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def selected_camera(self):
        i = self.camera_combo.currentIndex()
        return self.camera_options[i] if 0 <= i < len(self.camera_options) else None

    def selected_preset(self):
        i = self.preset_combo.currentIndex()
        return VIDEO_PRESETS[i] if 0 <= i < len(VIDEO_PRESETS) else None

    def selected_audio_input(self):
        i = self.audio_input_combo.currentIndex()
        return self.audio_input_options[i] if 0 <= i < len(self.audio_input_options) else None

    def selected_audio_output(self):
        i = self.audio_output_combo.currentIndex()
        return self.audio_output_options[i] if 0 <= i < len(self.audio_output_options) else None

    def select_by_settings(self, settings: config.Settings) -> None:
        for i, opt in enumerate(self.camera_options):
            if opt.index == settings.camera_index and opt.backend_name == settings.camera_backend_name:
                self.camera_combo.setCurrentIndex(i)
                break
        for i, preset in enumerate(VIDEO_PRESETS):
            if preset["label"] == settings.video_preset_label:
                self.preset_combo.setCurrentIndex(i)
                break
        for i, opt in enumerate(self.audio_input_options):
            if opt.index == settings.audio_input_index:
                self.audio_input_combo.setCurrentIndex(i)
                break
        for i, opt in enumerate(self.audio_output_options):
            if opt.index == settings.audio_output_index:
                self.audio_output_combo.setCurrentIndex(i)
                break
