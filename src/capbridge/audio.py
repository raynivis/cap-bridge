"""AudioEngine: passthrough do áudio da placa para a saída escolhida.

InputStream e OutputStream ficam separados porque, no Windows, o WASAPI
não faz duplex entre dois dispositivos diferentes. A ligação entre os
dois é o RingBuffer, que também guarda o atraso alvo (ver
PLANEJAMENTO.md, seção 7): o buffer é pré-preenchido com silêncio até o
atraso configurado.

A correção contínua de drift (`_drift_correct`, mais abaixo) ficou
**desligada** por pedido explícito do usuário: mesmo suavizada com
crossfade, ela ainda era perceptível como um leve chiado de fundo, e o
usuário preferiu abrir mão da correção pra ficar 100% limpo e poder usar
atraso bem baixo (perto de 0ms) — confirmado que sem ela o áudio fica
sem nenhum ruído perceptível. A troca: numa sessão bem longa, o atraso
real pode ir se afastando aos poucos do valor configurado no slider
(drift medido nessa placa: ~9-16ms por segundo), sem nada corrigindo
isso automaticamente. Ver PLANEJAMENTO.md, Fase 3, pra esse histórico.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import sounddevice as sd

from capbridge.ringbuffer import RingBuffer

_DRIFT_TOLERANCE_MS = 5.0
_STALE_SECONDS = 1.5  # sem callback de áudio por mais que isso -> considera caído
# Fração máxima de cada bloco de áudio que pode ser corrigida por
# callback. Expressa como fração (não um nº fixo de ms) porque o tamanho
# do bloco entregue pelo driver varia; assim a capacidade de correção
# escala automaticamente com a taxa real de callback.
#
# Medido contra hardware real: com 10% (~113 frames = ~2,35ms por
# correção, a ~38 callbacks/s) cada `drop()` tira um pedaço grande o
# bastante do meio do áudio pra criar uma descontinuidade audível — um
# "chiado"/estalo de fundo toda vez que a correção disparava (~4x/s). A
# correção em si sobrava de capacidade (dava pra corrigir ~92ms/s, só
# precisando de ~9-16ms/s de verdade), então 3% (~0,7ms por passo) ainda
# cobre o drift real com folga, só que em passos pequenos demais pra
# soar como um clique.
_DRIFT_MAX_FRACTION = 0.03


@dataclass
class AudioStats:
    underruns: int = 0
    overruns: int = 0


class AudioEngine:
    def __init__(
        self,
        input_device: int,
        output_device: int,
        samplerate: int,
        channels: int,
        target_delay_ms: float = 80.0,
        buffer_seconds: float = 1.5,
        input_device_name: str | None = None,
        output_device_name: str | None = None,
    ) -> None:
        self.volume = 1.0
        self.muted = False
        self.invert_channels = False
        self.target_delay_ms = target_delay_ms
        self.stats = AudioStats()

        self._samplerate = samplerate
        self._channels = channels
        self._input_device = input_device
        self._output_device = output_device
        # Guardar o nome permite reconectar depois de um desplugue mesmo que
        # o Windows reatribua o índice numérico do dispositivo.
        self._input_device_name = input_device_name
        self._output_device_name = output_device_name
        self._buffer = RingBuffer(int(samplerate * buffer_seconds), channels)
        self._drift_tolerance_frames = max(1, int(samplerate * _DRIFT_TOLERANCE_MS / 1000))
        self._input_stream: sd.InputStream | None = None
        self._output_stream: sd.OutputStream | None = None
        # `stream.active` nem sempre reflete rápido o sumiço de um
        # dispositivo USB; acompanhar o instante do último callback dá uma
        # segunda forma, independente, de notar que o áudio parou de fluir.
        self._last_input_time = 0.0
        self._last_output_time = 0.0
        # Histórico curto de nível de entrada, usado só pela calibração
        # automática de atraso (ver calibration.py) pra achar o instante
        # de um pico sonoro. Fica limitado em tamanho pra não crescer sem
        # limite fora de uma calibração.
        self._level_samples: list[tuple[float, float]] = []

    @property
    def target_delay_frames(self) -> int:
        return int(self._samplerate * self.target_delay_ms / 1000)

    def set_target_delay_ms(self, ms: float) -> None:
        old_target = self.target_delay_frames
        self.target_delay_ms = max(0.0, ms)
        diff = self.target_delay_frames - old_target
        if diff > 0:
            self._buffer.pad(diff)
        elif diff < 0:
            self._buffer.drop(-diff)

    def start(self) -> None:
        self._buffer.pad(self.target_delay_frames)
        # latency='high' dá mais buffer de hardware, tolerando melhor os
        # pequenos atrasos do GIL do Python quando a UI/vídeo estão
        # ocupados (ver PLANEJAMENTO.md, seção 6.2).
        self._input_stream = sd.InputStream(
            device=self._resolve_device(self._input_device, self._input_device_name, "max_input_channels"),
            channels=self._channels,
            samplerate=self._samplerate,
            dtype="float32",
            latency="high",
            callback=self._on_input,
        )
        self._output_stream = sd.OutputStream(
            device=self._resolve_device(self._output_device, self._output_device_name, "max_output_channels"),
            channels=self._channels,
            samplerate=self._samplerate,
            dtype="float32",
            latency="high",
            callback=self._on_output,
        )
        now = time.perf_counter()
        self._last_input_time = now
        self._last_output_time = now
        self._input_stream.start()
        self._output_stream.start()

    def stop(self) -> None:
        for stream in (self._input_stream, self._output_stream):
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except sd.PortAudioError:
                    pass
        self._input_stream = None
        self._output_stream = None

    def is_active(self) -> bool:
        if self._input_stream is None or self._output_stream is None:
            return False
        try:
            flags_ok = bool(self._input_stream.active and self._output_stream.active)
        except sd.PortAudioError:
            return False
        now = time.perf_counter()
        fresh = (now - self._last_input_time) < _STALE_SECONDS and (now - self._last_output_time) < _STALE_SECONDS
        return flags_ok and fresh

    def _resolve_device(self, index: int, name: str | None, channel_key: str) -> int:
        if name is None:
            return index
        try:
            for i, dev in enumerate(sd.query_devices()):
                if dev["name"] == name and dev[channel_key] > 0:
                    return i
        except sd.PortAudioError:
            pass
        return index

    def _on_input(self, indata, frames, time_info, status) -> None:
        now = time.perf_counter()
        self._last_input_time = now
        if status.input_overflow:
            self.stats.overruns += 1
        data = indata
        if self.invert_channels and data.shape[1] >= 2:
            data = data[:, ::-1]
        self._buffer.write(data)

        level = float(np.sqrt(np.mean(np.square(indata))))
        self._level_samples.append((now, level))
        if len(self._level_samples) > 2000:
            del self._level_samples[: len(self._level_samples) - 2000]

    def recent_levels(self) -> list[tuple[float, float]]:
        """Cópia do histórico recente de nível de entrada (timestamp, RMS)."""
        return list(self._level_samples)

    def _on_output(self, outdata, frames, time_info, status) -> None:
        self._last_output_time = time.perf_counter()
        if status.output_underflow:
            self.stats.underruns += 1
        # self._drift_correct(frames) — desligado, ver docstring do módulo.
        data = self._buffer.read(frames)
        if self.muted:
            outdata[:] = 0.0
        else:
            np.multiply(data, self.volume, out=outdata)
            if self.volume > 1.0:
                # Acima de 100% (ganho/boost) o sinal pode passar de ±1.0 —
                # limita pra não dar um clipping/estouro imprevisível no driver.
                np.clip(outdata, -1.0, 1.0, out=outdata)

    def _drift_correct(self, frames: int) -> None:
        diff = self._buffer.level - self.target_delay_frames
        max_step = max(1, int(frames * _DRIFT_MAX_FRACTION))
        if diff > self._drift_tolerance_frames:
            self._buffer.drop(min(diff, max_step))
        elif diff < -self._drift_tolerance_frames:
            self._buffer.stretch(min(-diff, max_step))

    @property
    def buffer_level(self) -> int:
        return self._buffer.level
