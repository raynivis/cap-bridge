"""VideoWorker: captura em thread separada, emite o frame mais recente para a UI."""

from __future__ import annotations

import cv2
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage


class VideoWorker(QThread):
    frame_ready = Signal(QImage)
    error = Signal(str)

    def __init__(
        self,
        camera_index: int,
        backend: int,
        fourcc: str,
        width: int,
        height: int,
        fps: int,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._camera_index = camera_index
        self._backend = backend
        self._fourcc = fourcc
        self._width = width
        self._height = height
        self._fps = fps
        self._running = False

    def run(self) -> None:
        cap = cv2.VideoCapture(self._camera_index, self._backend)
        if not cap.isOpened():
            self.error.emit("Não foi possível abrir a câmera com o backend selecionado.")
            return

        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*self._fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
        cap.set(cv2.CAP_PROP_FPS, self._fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # descarta frames antigos no driver, quando suportado

        self._running = True
        try:
            while self._running:
                ok, frame = cap.read()
                if not ok:
                    continue
                self.frame_ready.emit(_bgr_to_qimage(frame))
        finally:
            cap.release()

    def stop(self) -> None:
        self._running = False
        self.wait(2000)


def _bgr_to_qimage(frame) -> QImage:
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    height, width, channels = rgb.shape
    bytes_per_line = channels * width
    # .copy() para a QImage ter seu próprio buffer: o array do OpenCV é
    # reaproveitado no próximo cap.read() e seria sobrescrito.
    return QImage(rgb.data, width, height, bytes_per_line, QImage.Format.Format_RGB888).copy()
