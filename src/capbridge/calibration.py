"""Calibração automática do atraso (ver PLANEJAMENTO.md, seção 7.2.3).

O usuário produz um evento com som e imagem simultâneos e bem nítidos
(um aplauso, um flash) enquanto a calibração está "armada". O
calibrador acha o instante da maior mudança súbita de brilho no vídeo
e o instante do maior pico de nível no áudio, e sugere o atraso
necessário para que a reprodução do áudio fique alinhada com o vídeo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

_MAX_SUGGESTED_DELAY_MS = 1000.0
_MIN_SUGGESTED_DELAY_MS = 0.0


@dataclass
class _Sample:
    timestamp: float
    value: float


@dataclass
class DelayCalibrator:
    video_samples: list[_Sample] = field(default_factory=list)
    audio_samples: list[_Sample] = field(default_factory=list)

    def add_video_sample(self, timestamp: float, brightness: float) -> None:
        self.video_samples.append(_Sample(timestamp, brightness))

    def add_audio_sample(self, timestamp: float, level: float) -> None:
        self.audio_samples.append(_Sample(timestamp, level))

    @staticmethod
    def _onset_time(samples: list[_Sample]) -> float | None:
        """Instante da maior variação súbita (o "pico") da série."""
        if len(samples) < 2:
            return None
        best_delta = -1.0
        best_time = None
        for prev, curr in zip(samples, samples[1:]):
            delta = abs(curr.value - prev.value)
            if delta > best_delta:
                best_delta = delta
                best_time = curr.timestamp
        return best_time

    def suggested_delay_ms(self) -> float | None:
        video_time = self._onset_time(self.video_samples)
        audio_time = self._onset_time(self.audio_samples)
        if video_time is None or audio_time is None:
            return None
        delay_ms = (video_time - audio_time) * 1000
        return max(_MIN_SUGGESTED_DELAY_MS, min(_MAX_SUGGESTED_DELAY_MS, delay_ms))
