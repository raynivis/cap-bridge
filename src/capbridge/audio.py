"""AudioEngine: passthrough do áudio da placa para a saída escolhida.

InputStream e OutputStream ficam separados porque, no Windows, o WASAPI
não faz duplex entre dois dispositivos diferentes. A ligação entre os
dois é o RingBuffer; sincronia fina (atraso ajustável, correção de
drift) é trabalho da Fase 2.
"""

from __future__ import annotations

import numpy as np
import sounddevice as sd

from capbridge.ringbuffer import RingBuffer


class AudioEngine:
    def __init__(
        self,
        input_device: int,
        output_device: int,
        samplerate: int,
        channels: int,
        buffer_seconds: float = 0.5,
    ) -> None:
        self.volume = 1.0
        self.muted = False
        self.invert_channels = False

        self._samplerate = samplerate
        self._channels = channels
        self._input_device = input_device
        self._output_device = output_device
        self._buffer = RingBuffer(int(samplerate * buffer_seconds), channels)
        self._input_stream: sd.InputStream | None = None
        self._output_stream: sd.OutputStream | None = None

    def start(self) -> None:
        self._input_stream = sd.InputStream(
            device=self._input_device,
            channels=self._channels,
            samplerate=self._samplerate,
            dtype="float32",
            callback=self._on_input,
        )
        self._output_stream = sd.OutputStream(
            device=self._output_device,
            channels=self._channels,
            samplerate=self._samplerate,
            dtype="float32",
            callback=self._on_output,
        )
        self._input_stream.start()
        self._output_stream.start()

    def stop(self) -> None:
        for stream in (self._input_stream, self._output_stream):
            if stream is not None:
                stream.stop()
                stream.close()
        self._input_stream = None
        self._output_stream = None

    def _on_input(self, indata, frames, time_info, status) -> None:
        data = indata
        if self.invert_channels and data.shape[1] >= 2:
            data = data[:, ::-1]
        self._buffer.write(data)

    def _on_output(self, outdata, frames, time_info, status) -> None:
        data = self._buffer.read(frames)
        if self.muted:
            outdata[:] = 0.0
        else:
            np.multiply(data, self.volume, out=outdata)

    @property
    def buffer_level(self) -> int:
        return self._buffer.level
