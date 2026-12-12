"""Tela inicial: escolha manual de câmera, formato e dispositivos de áudio."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

# Pistas de nome usadas só pra SUGERIR qual entrada de áudio pertence à
# mesma placa de captura da câmera escolhida. É uma ajuda opcional — a
# seleção manual continua sendo o caminho principal (ver PLANEJAMENTO.md).
_AUDIO_NAME_HINTS = ("usb audio", "digital audio", "usb digital")

from capbridge import config
from capbridge.devices import (
    AUDIO_FORMAT_PRESETS,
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

        self.audio_format_combo = QComboBox()
        self.audio_format_combo.addItems([preset["label"] for preset in AUDIO_FORMAT_PRESETS])

        self.suggest_button = QPushButton("Sugerir áudio da mesma placa")
        self.suggest_button.clicked.connect(self._suggest_audio_input)

        audio_input_row = QHBoxLayout()
        audio_input_row.addWidget(self.audio_input_combo)
        audio_input_row.addWidget(self.suggest_button)

        form = QFormLayout()
        form.addRow("Câmera (placa de captura):", self.camera_combo)
        form.addRow("Formato/resolução:", self.preset_combo)
        form.addRow("Entrada de áudio:", audio_input_row)
        form.addRow("Saída de áudio:", self.audio_output_combo)
        form.addRow("Forçar formato de áudio:", self.audio_format_combo)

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

    def selected_audio_format(self):
        i = self.audio_format_combo.currentIndex()
        return AUDIO_FORMAT_PRESETS[i] if 0 <= i < len(AUDIO_FORMAT_PRESETS) else AUDIO_FORMAT_PRESETS[0]

    def _suggest_audio_input(self) -> None:
        for i, opt in enumerate(self.audio_input_options):
            name_lower = opt.name.lower()
            if any(hint in name_lower for hint in _AUDIO_NAME_HINTS):
                self.audio_input_combo.setCurrentIndex(i)
                return

    def select_by_settings(self, settings: config.Settings) -> None:
        # Prefere casar por nome (e VID:PID, no caso da câmera), já que o
        # índice numérico pode mudar entre reinícios ou ao desplugar/religar
        # o dispositivo. Cai pro índice só se não achar por nome.
        for i, opt in enumerate(self.camera_options):
            if opt.name == settings.camera_name and opt.vid == settings.camera_vid and opt.pid == settings.camera_pid:
                self.camera_combo.setCurrentIndex(i)
                break
        else:
            for i, opt in enumerate(self.camera_options):
                if opt.index == settings.camera_index:
                    self.camera_combo.setCurrentIndex(i)
                    break

        for i, preset in enumerate(VIDEO_PRESETS):
            if preset["label"] == settings.video_preset_label:
                self.preset_combo.setCurrentIndex(i)
                break

        for i, opt in enumerate(self.audio_input_options):
            if opt.name == settings.audio_input_name:
                self.audio_input_combo.setCurrentIndex(i)
                break
        else:
            for i, opt in enumerate(self.audio_input_options):
                if opt.index == settings.audio_input_index:
                    self.audio_input_combo.setCurrentIndex(i)
                    break

        for i, opt in enumerate(self.audio_output_options):
            if opt.name == settings.audio_output_name:
                self.audio_output_combo.setCurrentIndex(i)
                break
        else:
            for i, opt in enumerate(self.audio_output_options):
                if opt.index == settings.audio_output_index:
                    self.audio_output_combo.setCurrentIndex(i)
                    break

        for i, preset in enumerate(AUDIO_FORMAT_PRESETS):
            if preset["label"] == settings.audio_format_label:
                self.audio_format_combo.setCurrentIndex(i)
                break
