"""Enumeração de câmeras (UVC) e dispositivos de áudio (UAC) para a UI."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import sounddevice as sd
from cv2_enumerate_cameras import enumerate_cameras

# Captura via ffmpeg (backend dshow), não mais cv2.VideoCapture — ver
# PLANEJAMENTO.md, seção "Fase 3": o OpenCV nunca negocia MJPG de verdade
# nessa placa (sempre volta YUY2, travando a banda em ~10fps a 1080p), mas
# o ffmpeg consegue, do mesmo jeito que o app Câmera do Windows. Por isso
# os presets pedem MJPG por padrão; as opções YUY2 continuam disponíveis
# como modo de compatibilidade pra placas que não suportem MJPG.
VIDEO_PRESETS = [
    {"label": "1920x1080 60fps MJPG (recomendado)", "width": 1920, "height": 1080, "fps": 60, "vcodec": "mjpeg"},
    {"label": "1920x1080 30fps MJPG", "width": 1920, "height": 1080, "fps": 30, "vcodec": "mjpeg"},
    {"label": "1280x720 60fps MJPG", "width": 1280, "height": 720, "fps": 60, "vcodec": "mjpeg"},
    {"label": "1280x720 30fps MJPG", "width": 1280, "height": 720, "fps": 30, "vcodec": "mjpeg"},
    {"label": "1280x720 YUY2 (modo compatível, sem MJPG)", "width": 1280, "height": 720, "fps": 25, "pixel_format": "yuyv422"},
    {"label": "640x480 YUY2 (modo compatível, mais leve)", "width": 640, "height": 480, "fps": 30, "pixel_format": "yuyv422"},
]

AUDIO_SAMPLERATE_PRESETS = [48000, 44100, 96000]

# "Automático" usa a taxa/canais padrão do dispositivo escolhido. As
# opções fixas servem para forçar um formato quando o driver reporta
# algo errado (ex.: o defeito conhecido do MS2109, que varia entre
# 96 kHz mono e 48 kHz estéreo — ver PLANEJAMENTO.md, seção 2.1).
AUDIO_FORMAT_PRESETS = [
    {"label": "Automático (padrão do dispositivo)", "samplerate": None, "channels": None},
    {"label": "48000 Hz, estéreo", "samplerate": 48000, "channels": 2},
    {"label": "48000 Hz, mono", "samplerate": 48000, "channels": 1},
    {"label": "44100 Hz, estéreo", "samplerate": 44100, "channels": 2},
    {"label": "96000 Hz, mono", "samplerate": 96000, "channels": 1},
    {"label": "96000 Hz, estéreo", "samplerate": 96000, "channels": 2},
]


@dataclass
class CameraOption:
    label: str
    name: str
    index: int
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
    # Enumera só uma vez (DSHOW é o suficiente pra listar nome/VID:PID) —
    # a captura em si não usa mais esse backend, é feita via ffmpeg.
    options: list[CameraOption] = []
    for cam in enumerate_cameras(cv2.CAP_DSHOW):
        vidpid = f"  ({cam.vid:04X}:{cam.pid:04X})" if cam.vid is not None else ""
        options.append(
            CameraOption(
                label=f"{cam.name}{vidpid}",
                name=cam.name,
                index=cam.index,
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
