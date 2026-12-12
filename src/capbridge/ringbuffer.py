"""Ring buffer de áudio (um produtor, um consumidor) usado pelo AudioEngine."""

from __future__ import annotations

import threading

import numpy as np


class RingBuffer:
    def __init__(self, capacity_frames: int, channels: int) -> None:
        self._capacity = capacity_frames
        self._channels = channels
        self._data = np.zeros((capacity_frames, channels), dtype="float32")
        self._write_pos = 0
        self._read_pos = 0
        self._filled = 0
        self._lock = threading.Lock()

    def write(self, samples: np.ndarray) -> None:
        with self._lock:
            n = len(samples)
            if n > self._capacity:
                samples = samples[-self._capacity :]
                n = self._capacity

            end = self._write_pos + n
            if end <= self._capacity:
                self._data[self._write_pos : end] = samples
            else:
                first = self._capacity - self._write_pos
                self._data[self._write_pos :] = samples[:first]
                self._data[: end - self._capacity] = samples[first:]
            self._write_pos = end % self._capacity

            self._filled = min(self._capacity, self._filled + n)
            if self._filled == self._capacity:
                # buffer cheio: as amostras mais antigas acabaram de ser
                # sobrescritas, então a leitura some junto com a escrita.
                self._read_pos = self._write_pos

    def read(self, n: int) -> np.ndarray:
        with self._lock:
            out = np.zeros((n, self._channels), dtype="float32")
            take = min(n, self._filled)
            if take > 0:
                end = self._read_pos + take
                if end <= self._capacity:
                    out[:take] = self._data[self._read_pos : end]
                else:
                    first = self._capacity - self._read_pos
                    out[:first] = self._data[self._read_pos :]
                    out[first:take] = self._data[: end - self._capacity]
                self._read_pos = end % self._capacity
                self._filled -= take
            return out

    @property
    def level(self) -> int:
        with self._lock:
            return self._filled

    @property
    def capacity(self) -> int:
        return self._capacity
