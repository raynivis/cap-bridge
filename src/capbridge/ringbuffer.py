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

    def pad(self, n: int) -> None:
        """Insere N frames de silêncio, aumentando o atraso (nível do buffer).

        Usado só para mudanças deliberadas e pontuais do atraso alvo (o
        usuário moveu o slider) — um corte abrupto ali é esperado. Para a
        correção contínua de drift, usar stretch(), que é bem menos audível.
        """
        if n <= 0:
            return
        self.write(np.zeros((n, self._channels), dtype="float32"))

    def stretch(self, n: int) -> None:
        """Repete a amostra mais recente N vezes (correção de drift).

        Mais discreto que inserir silêncio: evita um corte abrupto no
        áudio quando o buffer precisa crescer um pouco para acompanhar
        o atraso alvo.
        """
        if n <= 0:
            return
        with self._lock:
            if self._filled == 0:
                last_sample = np.zeros(self._channels, dtype="float32")
            else:
                last_index = (self._write_pos - 1) % self._capacity
                last_sample = self._data[last_index].copy()
        self.write(np.tile(last_sample, (n, 1)))

    def drop(self, n: int, fade: int = 32) -> None:
        """Descarta N frames mais antigos, reduzindo o atraso (nível do buffer).

        Corte seco (só avançar read_pos) cria uma descontinuidade audível
        toda vez que a correção de drift dispara — mais perceptível quanto
        mais perto de zero for o atraso-alvo, porque aí a correção precisa
        disparar com muito mais frequência. Por isso, logo depois do corte,
        suaviza os primeiros `fade` samples com um crossfade linear a partir
        do nível do último sample já tocado — assim a transição não soa
        como um estalo/"chiado", mesmo disparando a cada poucos callbacks.
        """
        with self._lock:
            n = min(n, self._filled)
            if n <= 0:
                return
            actual_fade = min(fade, self._filled - n)
            if actual_fade > 0:
                before_idx = (self._read_pos - 1) % self._capacity
                reference = self._data[before_idx].copy()
                idx = (self._read_pos + n + np.arange(actual_fade)) % self._capacity
                t = (np.arange(1, actual_fade + 1, dtype="float32") / actual_fade).reshape(-1, 1)
                self._data[idx] = self._data[idx] * t + reference * (1 - t)
            self._read_pos = (self._read_pos + n) % self._capacity
            self._filled -= n

    @property
    def level(self) -> int:
        with self._lock:
            return self._filled

    @property
    def capacity(self) -> int:
        return self._capacity
