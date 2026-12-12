"""VideoWorker: captura em thread separada, com reconexão automática.

Captura via ffmpeg (o próprio backend dshow do ffmpeg), não mais
cv2.VideoCapture. O OpenCV nunca negocia MJPG de verdade nessa placa
(mesmo pedindo MJPG, sempre volta YUY2 — confirmado manualmente — o que
trava a banda em ~10fps a 1080p) e o backend MSMF do OpenCV trava ao
abrir. O ffmpeg, construindo o próprio grafo DirectShow, consegue
negociar MJPG igual ao app Câmera do Windows: confirmado manualmente
1920x1080@60 sustentado na placa real.

Um processo `ffmpeg -f dshow ...` é iniciado com stdout em pipe,
entregando frames bgr24 crus (tamanho fixo = width*height*3 bytes cada).
Uma thread auxiliar só fica lendo esse pipe e empilhando frames prontos
numa fila pequena (no máximo 2 — descarta o mais velho se encher, pra
não acumular atraso); o loop principal consome com `queue.get(timeout=…)`,
o que dá um timeout de verdade tanto pra abrir quanto pra detectar um
travamento no meio da captura — diferente de um `stream.read()` direto,
que pode ficar bloqueado pra sempre sem decurso de EOF nem erro.

Isso também simplifica a reconexão: quando dá timeout (abrindo ou no
meio da captura), quem está esperando sempre tem a referência direta do
`subprocess.Popen` e pode matá-lo na hora — diferente do cv2.VideoCapture
antigo, que podia travar indefinidamente dentro da própria chamada de
abertura (medido na Fase 0), exigindo um esquema de "abandonar e colher
depois" só pra não vazar o handle do dispositivo.

Mesmo assim, mantemos o detector de "imagem parada" como rede de
segurança extra, pro caso de a placa ficar devolvendo o mesmo frame sem
nunca travar o processo nem fechar o pipe.
"""

from __future__ import annotations

import logging
import queue
import subprocess
import threading
import time

import cv2
import numpy as np
from cv2_enumerate_cameras import enumerate_cameras
from imageio_ffmpeg import get_ffmpeg_exe
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

_RECONNECT_WAIT_SECONDS = 1.5
_OPEN_TIMEOUT_SECONDS = 8.0
_FRAME_TIMEOUT_SECONDS = 5.0  # sem frame nenhum por esse tempo -> desconexão
_FREEZE_CHECK_STRIDE = 16
_FREEZE_SECONDS = 5.0  # imagem sem mudar por esse tempo -> desconexão

_log = logging.getLogger(__name__)
_FFMPEG_EXE = get_ffmpeg_exe()


class VideoWorker(QThread):
    frame_ready = Signal(QImage)
    error = Signal(str)
    connected = Signal(bool)
    fps_measured = Signal(float)
    # (timestamp, brilho médio do frame) — usado pela calibração automática
    # de atraso (calibration.py) pra achar o instante de um flash/mudança
    # visual nítida.
    brightness_sample = Signal(float, float)

    def __init__(
        self,
        camera_index: int,
        width: int,
        height: int,
        fps: int,
        vcodec: str | None = None,
        pixel_format: str | None = None,
        name: str | None = None,
        vid: int | None = None,
        pid: int | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._camera_index = camera_index
        self._width = width
        self._height = height
        self._fps = fps
        self._vcodec = vcodec
        self._pixel_format = pixel_format
        self._name = name
        self._vid = vid
        self._pid = pid
        self._running = False
        self._frame_size = width * height * 3  # bgr24

    def run(self) -> None:
        self._running = True
        _log.info("worker iniciado: name=%r vid=%s pid=%s %sx%s@%s", self._name, self._vid, self._pid, self._width, self._height, self._fps)
        while self._running:
            name = self._resolve_name()
            if name is None:
                _log.warning("câmera %r não encontrada na enumeração", self._name)
                self.error.emit("Câmera não encontrada. Tentando de novo…")
                self._wait(_RECONNECT_WAIT_SECONDS)
                continue

            opened = self._open_with_timeout(name)
            if opened is None:
                _log.warning("falha ao abrir %r — aguardando %.1fs pra tentar de novo", name, _RECONNECT_WAIT_SECONDS)
                self.error.emit("Não foi possível abrir a câmera. Tentando de novo…")
                self._wait(_RECONNECT_WAIT_SECONDS)
                continue

            proc, frame_queue, first_frame = opened
            _log.info("câmera %r aberta com sucesso via ffmpeg", name)
            self.connected.emit(True)
            self._read_loop(frame_queue, first_frame)
            self._terminate(proc)
            if self._running:
                _log.warning("perdeu o sinal de vídeo — tentando reconectar")
                self.connected.emit(False)
                self._wait(_RECONNECT_WAIT_SECONDS)
        _log.info("worker encerrado (stop() chamado)")

    def _ffmpeg_args(self, name: str) -> list[str]:
        args = [_FFMPEG_EXE, "-hide_banner", "-loglevel", "error", "-f", "dshow"]
        if self._vcodec:
            args += ["-vcodec", self._vcodec]
        elif self._pixel_format:
            args += ["-pixel_format", self._pixel_format]
        args += [
            "-video_size", f"{self._width}x{self._height}",
            "-framerate", str(self._fps),
            "-i", f"video={name}",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
        ]
        return args

    def _open_with_timeout(self, name: str) -> tuple[subprocess.Popen, "queue.Queue[bytes | None]", bytes] | None:
        try:
            proc = subprocess.Popen(
                self._ffmpeg_args(name),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            _log.warning("falha ao iniciar o ffmpeg: %s", exc)
            return None

        frame_queue: "queue.Queue[bytes | None]" = queue.Queue(maxsize=2)
        threading.Thread(target=self._reader_thread, args=(proc, frame_queue), daemon=True).start()

        try:
            first = frame_queue.get(timeout=_OPEN_TIMEOUT_SECONDS)
        except queue.Empty:
            first = None

        if first is None:
            # Ou a abertura falhou rápido (dshow não achou o dispositivo),
            # ou travou sem dar erro — nos dois casos matamos o processo
            # direto: diferente do cv2.VideoCapture antigo, aqui sempre
            # temos a referência na mão, sem precisar "abandonar e colher
            # depois" (a thread leitora termina sozinha ao ver o pipe
            # fechar, não segura handle nenhum de dispositivo).
            self._terminate(proc)
            return None

        return proc, frame_queue, first

    def _reader_thread(self, proc: subprocess.Popen, frame_queue: "queue.Queue[bytes | None]") -> None:
        while True:
            data = _read_exact(proc.stdout, self._frame_size)
            while True:
                try:
                    frame_queue.put_nowait(data)
                    break
                except queue.Full:
                    try:
                        frame_queue.get_nowait()  # descarta o mais velho, mantém baixa latência
                    except queue.Empty:
                        pass
            if data is None:
                return  # EOF: processo morreu ou fechou o stdout — thread termina sozinha

    def _read_loop(self, frame_queue: "queue.Queue[bytes | None]", first_frame: bytes) -> None:
        frames_since_stat = 0
        last_stat = time.perf_counter()
        last_signature: np.ndarray | None = None
        last_change_time = time.perf_counter()

        pending: bytes | None = first_frame
        while self._running:
            if pending is not None:
                data = pending
                pending = None
            else:
                try:
                    data = frame_queue.get(timeout=_FRAME_TIMEOUT_SECONDS)
                except queue.Empty:
                    _log.warning("nenhum frame recebido por %.1fs — tratando como desconexão", _FRAME_TIMEOUT_SECONDS)
                    return
            if data is None:
                _log.warning("ffmpeg parou de entregar frames (EOF) — tratando como desconexão")
                return

            frame = np.frombuffer(data, dtype=np.uint8).reshape(self._height, self._width, 3)

            now = time.perf_counter()
            signature = frame[::_FREEZE_CHECK_STRIDE, ::_FREEZE_CHECK_STRIDE]
            self.brightness_sample.emit(now, float(signature.mean()))
            if last_signature is None or not np.array_equal(signature, last_signature):
                last_signature = signature.copy()
                last_change_time = now
            elif now - last_change_time >= _FREEZE_SECONDS:
                _log.warning("imagem sem mudar por %.1fs — tratando como desconexão e reabrindo", now - last_change_time)
                return

            self.frame_ready.emit(_bgr_to_qimage(frame))

            frames_since_stat += 1
            elapsed = now - last_stat
            if elapsed >= 1.0:
                self.fps_measured.emit(frames_since_stat / elapsed)
                frames_since_stat = 0
                last_stat = now

    def _terminate(self, proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass

    def _resolve_name(self) -> str | None:
        if self._name is None:
            return None
        try:
            cams = enumerate_cameras(cv2.CAP_DSHOW)
        except cv2.error as exc:
            _log.warning("enumerate_cameras falhou: %s", exc)
            return self._name

        _log.debug("enumerate_cameras viu: %s", [(c.index, c.name, c.vid, c.pid) for c in cams])
        for cam in cams:
            if cam.name == self._name and cam.vid == self._vid and cam.pid == self._pid:
                return cam.name
        _log.debug("câmera %r (%s:%s) não encontrada na enumeração", self._name, self._vid, self._pid)
        return None

    def _wait(self, seconds: float) -> None:
        deadline = time.perf_counter() + seconds
        while self._running and time.perf_counter() < deadline:
            time.sleep(0.05)

    def stop(self) -> None:
        self._running = False
        self.wait(2000)


def _read_exact(stream, size: int) -> bytes | None:
    """Lê exatamente `size` bytes do stdout do ffmpeg, ou None no EOF."""
    chunks = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:  # EOF: o processo morreu ou fechou o stdout
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _bgr_to_qimage(frame) -> QImage:
    # QImage lê BGR diretamente (Format_BGR888) — evita a conversão de cor
    # cv2.cvtColor (um passo a mais, por frame, que não faz falta).
    height, width, channels = frame.shape
    bytes_per_line = channels * width
    # .copy() para a QImage ter seu próprio buffer: o array do ffmpeg é
    # reaproveitado na próxima leitura e seria sobrescrito.
    return QImage(frame.data, width, height, bytes_per_line, QImage.Format.Format_BGR888).copy()
