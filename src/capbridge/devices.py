"""Enumeração de câmeras (UVC) e dispositivos de áudio (UAC) para a UI."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import sounddevice as sd
from cv2_enumerate_cameras import enumerate_cameras

VIDEO_BACKENDS = {
    "DSHOW": cv2.CAP_DSHOW,
    "MSMF": cv2.CAP_MSMF,
}

# Presets de formato de vídeo oferecidos na tela de seleção. A primeira
# opção é a mais compatível observada em placas de captura genéricas
# (ver PLANEJAMENTO.md, seção 2.3): MJPEG raramente é honrado de verdade,
# então o padrão pede YUY2 em 720p.
VIDEO_PRESETS = [
    {"label": "1280x720 YUY2 (recomendado)", "fourcc": "YUY2", "width": 1280, "height": 720, "fps": 30},
    {"label": "1920x1080 YUY2", "fourcc": "YUY2", "width": 1920, "height": 1080, "fps": 30},
    {"label": "1280x720 MJPG", "fourcc": "MJPG", "width": 1280, "height": 720, "fps": 30},
    {"label": "1920x1080 MJPG", "fourcc": "MJPG", "width": 1920, "height": 1080, "fps": 30},
]

AUDIO_SAMPLERATE_PRESETS = [48000, 44100, 96000]


@dataclass
class CameraOption:
    label: str
    name: str
    index: int
    backend_name: str
    backend: int
    vid: int | None
    pid: int | None


@dataclass
class AudioOption:
    label: str
    name: str
    index: int
    hostapi_name: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: float


def list_camera_options() -> list[CameraOption]:
    options: list[CameraOption] = []
    for backend_name, backend in VIDEO_BACKENDS.items():
        for cam in enumerate_cameras(backend):
            vidpid = f"  ({cam.vid:04X}:{cam.pid:04X})" if cam.vid is not None else ""
            options.append(
                CameraOption(
                    label=f"[{backend_name}] {cam.name}{vidpid}",
                    name=cam.name,
                    index=cam.index,
                    backend_name=backend_name,
                    backend=backend,
                    vid=cam.vid,
                    pid=cam.pid,
                )
            )
    return options


def _audio_options(filter_key: str) -> list[AudioOption]:
    hostapis = sd.query_hostapis()
    options: list[AudioOption] = []
    for idx, dev in enumerate(sd.query_devices()):
        if dev[filter_key] <= 0:
            continue
        hostapi_name = hostapis[dev["hostapi"]]["name"]
        options.append(
            AudioOption(
                label=f"{dev['name']} ({hostapi_name})",
                name=dev["name"],
                index=idx,
                hostapi_name=hostapi_name,
                max_input_channels=dev["max_input_channels"],
                max_output_channels=dev["max_output_channels"],
                default_samplerate=dev["default_samplerate"],
            )
        )
    return options


def list_audio_input_options() -> list[AudioOption]:
    return _audio_options("max_input_channels")


def list_audio_output_options() -> list[AudioOption]:
    return _audio_options("max_output_channels")
