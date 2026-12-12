"""VideoWorker: captura em thread separada, com reconexão automática.

Se a placa for desplugada, cap.read() começa a falhar. Depois de um
tempo sem frame nenhum, o worker considera a placa desconectada, libera
o VideoCapture e tenta reabrir periodicamente — procurando de novo pelo
nome/VID:PID (não só pelo índice numérico, que o Windows pode
reatribuir quando o dispositivo é replugado).

Abrir um VideoCapture para um dispositivo que acabou de sumir pode
TRAVAR por tempo indefinido dentro do próprio cv2.VideoCapture(...) —
isso foi medido na Fase 0 (algumas combinações de formato levam dezenas
de segundos, e um dispositivo removido pode nunca retornar). Por isso a
abertura roda numa thread auxiliar descartável, com um timeout: se não
responder a tempo, o loop de reconexão simplesmente tenta de novo depois
— em vez de ficar preso pra sempre esperando uma chamada que talvez
nunca volte.
"""

from __future__ import annotations

import logging
import queue
import threading
import time

import cv2
import numpy as np
from cv2_enumerate_cameras import enumerate_cameras
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

_MAX_CONSECUTIVE_FAILURES = 60  # ~2s sem frame -> considera desconectada
_RECONNECT_WAIT_SECONDS = 1.5
_OPEN_TIMEOUT_SECONDS = 8.0
# Um desplugue/replugue rápido (poucos segundos) muitas vezes nem chega a
# fazer cap.read() falhar: o grafo do DirectShow fica "congelado",
# devolvendo sempre sucesso com o mesmo frame antigo, sem nunca sinalizar
# erro. Por isso também detectamos "imagem parada" comparando uma
# amostra subsampleada do frame — se não mudar por tempo demais, trata
# como desconexão de qualquer jeito.
_FREEZE_CHECK_STRIDE = 16
_FREEZE_SECONDS = 5.0

_log = logging.getLogger(__name__)


class VideoWorker(QThread):
    frame_ready = Signal(QImage)
    error = Signal(str)
    connected = Signal(bool)
    fps_measured = Signal(float)

    def __init__(
        self,
        camera_index: int,
        backend: int,
        fourcc: str,
        width: int,
        height: int,
        fps: int,
        name: str | None = None,
        vid: int | None = None,
        pid: int | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._camera_index = camera_index
        self._backend = backend
        self._fourcc = fourcc
        self._width = width
        self._height = height
        self._fps = fps
        self._name = name
        self._vid = vid
        self._pid = pid
        self._running = False
        self._pending_abandoned: list["queue.Queue"] = []

    def run(self) -> None:
        self._running = True
        _log.info("worker iniciado: index=%s backend=%s name=%r vid=%s pid=%s", self._camera_index, self._backend, self._name, self._vid, self._pid)
        while self._running:
            index = self._resolve_index()
            _log.debug("tentando abrir índice=%s", index)
            cap = self._open_with_timeout(index)
            if cap is None:
                _log.warning("falha ao abrir índice=%s — aguardando %.1fs pra tentar de novo", index, _RECONNECT_WAIT_SECONDS)
                self.error.emit("Não foi possível abrir a câmera. Tentando de novo…")
                self._wait(_RECONNECT_WAIT_SECONDS)
                continue

            _log.info("câmera aberta com sucesso em índice=%s", index)
            self.connected.emit(True)
            self._read_loop(cap)
            cap.release()
            if self._running:
                _log.warning("perdeu o sinal de vídeo (muitas leituras falhando seguidas) — tentando reconectar")
                self.connected.emit(False)
                self._wait(_RECONNECT_WAIT_SECONDS)
        _log.info("worker encerrado (stop() chamado)")

    def _open_with_timeout(self, index: int) -> cv2.VideoCapture | None:
        self._reap_abandoned()

        result: queue.Queue = queue.Queue(maxsize=1)
        abandoned = threading.Event()
        opener = threading.Thread(target=self._try_open, args=(index, result, abandoned), daemon=True)
        opener.start()
        try:
            return result.get(timeout=_OPEN_TIMEOUT_SECONDS)
        except queue.Empty:
            # A thread auxiliar pode ainda estar presa num cv2.VideoCapture
            # que nunca retorna. `abandoned` avisa que, se ela terminar
            # mais tarde (com sucesso ou não), deve liberar o dispositivo
            # sozinha — sem isso, um VideoCapture aberto com sucesso DEPOIS
            # do timeout ficaria esquecido numa fila que ninguém mais lê,
            # prendendo o dispositivo até o coletor de lixo passar (o que
            # pode nunca acontecer logo, e bloquearia a próxima tentativa
            # de reconexão no mesmo dispositivo). `_reap_abandoned` ainda
            # cobre a brecha de corrida entre o aviso e o `put` da thread.
            _log.warning("abertura do índice=%s não respondeu em %.1fs — abandonando essa tentativa", index, _OPEN_TIMEOUT_SECONDS)
            abandoned.set()
            self._pending_abandoned.append(result)
            return None

    def _reap_abandoned(self) -> None:
        """Libera qualquer VideoCapture de uma tentativa já desistida que acabou abrindo com sucesso depois do timeout."""
        still_pending = []
        for q in self._pending_abandoned:
            try:
                cap = q.get_nowait()
            except queue.Empty:
                still_pending.append(q)
            else:
                if cap is not None:
                    _log.info("tentativa abandonada acabou abrindo a câmera depois do timeout — liberando pra não travar o dispositivo")
                    cap.release()
        self._pending_abandoned = still_pending

    def _try_open(self, index: int, result: "queue.Queue", abandoned: threading.Event) -> None:
        cap = cv2.VideoCapture(index, self._backend)
        if not cap.isOpened():
            _log.debug("índice=%s: cv2.VideoCapture.isOpened() == False", index)
            cap.release()
            if not abandoned.is_set():
                result.put(None)
            return

        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*self._fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
        cap.set(cv2.CAP_PROP_FPS, self._fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # descarta frames antigos no driver, quando suportado

        ok, _ = cap.read()
        if not ok or abandoned.is_set():
            _log.debug("índice=%s: primeiro cap.read() falhou=%s (abandoned=%s)", index, not ok, abandoned.is_set())
            cap.release()
            if not ok and not abandoned.is_set():
                result.put(None)
            return

        try:
            result.put(cap, block=False)
        except queue.Full:
            cap.release()

    def _read_loop(self, cap: cv2.VideoCapture) -> None:
        consecutive_failures = 0
        frames_since_stat = 0
        last_stat = time.perf_counter()
        last_signature: np.ndarray | None = None
        last_change_time = time.perf_counter()
        while self._running:
            ok, frame = cap.read()
            if not ok:
                consecutive_failures += 1
                if consecutive_failures >= _MAX_CONSECUTIVE_FAILURES:
                    _log.warning("%d leituras seguidas falharam — desistindo deste VideoCapture", consecutive_failures)
                    return
                continue
            consecutive_failures = 0

            now = time.perf_counter()
            signature = frame[::_FREEZE_CHECK_STRIDE, ::_FREEZE_CHECK_STRIDE]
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

    def _resolve_index(self) -> int:
        if self._name is None:
            return self._camera_index
        try:
            cams = enumerate_cameras(self._backend)
        except cv2.error as exc:
            _log.warning("enumerate_cameras falhou: %s", exc)
            return self._camera_index

        _log.debug("enumerate_cameras viu: %s", [(c.index, c.name, c.vid, c.pid) for c in cams])
        for cam in cams:
            if cam.name == self._name and cam.vid == self._vid and cam.pid == self._pid:
                return cam.index
        _log.debug("câmera %r (%s:%s) não encontrada na enumeração — usando último índice conhecido %s", self._name, self._vid, self._pid, self._camera_index)
        return self._camera_index

    def _wait(self, seconds: float) -> None:
        deadline = time.perf_counter() + seconds
        while self._running and time.perf_counter() < deadline:
            time.sleep(0.05)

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
