import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from capbridge import config
from capbridge.logging_setup import setup_logging
from capbridge.ui.main_window import MainWindow
from capbridge.ui.settings_dialog import SettingsDialog


def run() -> int:
    setup_logging()
    app = QApplication(sys.argv)

    dialog = SettingsDialog()

    if not dialog.camera_options:
        QMessageBox.critical(None, "CapBridge", "Nenhuma câmera encontrada no sistema.")
        return 1
    if not dialog.audio_input_options:
        QMessageBox.critical(None, "CapBridge", "Nenhum dispositivo de entrada de áudio encontrado.")
        return 1
    if not dialog.audio_output_options:
        QMessageBox.critical(None, "CapBridge", "Nenhum dispositivo de saída de áudio encontrado.")
        return 1

    dialog.select_by_settings(config.load_settings())

    if dialog.exec() != SettingsDialog.DialogCode.Accepted:
        return 0

    window = MainWindow(
        camera=dialog.selected_camera(),
        preset=dialog.selected_preset(),
        audio_input=dialog.selected_audio_input(),
        audio_output=dialog.selected_audio_output(),
        audio_format=dialog.selected_audio_format(),
    )
    window.show()
    return app.exec()
