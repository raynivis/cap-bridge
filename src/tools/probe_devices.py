"""Fase 0 — diagnóstico de hardware.

Lista câmeras (UVC) e dispositivos de áudio (UAC) do sistema, tenta
identificar o chip da placa de captura pelo VID:PID e, opcionalmente,
testa formatos de vídeo (MJPG/YUY2 em DSHOW/MSMF) e de áudio
(taxa/canais) para descobrir o que a placa realmente aceita.

Uso:
    python tools/probe_devices.py                      # só lista
    python tools/probe_devices.py --probe-video         # abre as câmeras e mede fps real
    python tools/probe_devices.py --probe-audio          # testa combinações de taxa/canais
    python tools/probe_devices.py --probe-audio --record 3 --audio-index 9  # grava 3s e mede nível por canal
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass

import cv2
import numpy as np
import sounddevice as sd
from cv2_enumerate_cameras import enumerate_cameras

# VID:PID conhecidos de chips MacroSilicon usados nessas placas de captura.
KNOWN_CHIPS = {
    (0x534D, 0x2109): "MacroSilicon MS2109 (USB 2.0, MJPEG 1080p30)",
    (0x534D, 0x2130): "MacroSilicon MS2130 (USB 3.0, YUY2/MJPEG 1080p60)",
    (0x534D, 0x2100): "MacroSilicon MS2100 (captura analógica)",
    (0x534D, 0x2106): "MacroSilicon MS2106 (captura analógica)",
}

VIDEO_BACKENDS = {
    "DSHOW": cv2.CAP_DSHOW,
    "MSMF": cv2.CAP_MSMF,
}

FOURCCS = ["MJPG", "YUY2"]

RESOLUTIONS = [
    (1920, 1080, 30),
    (1920, 1080, 60),
    (1280, 720, 30),
    (1280, 720, 60),
]

AUDIO_FORMATS = [
    (44100, 2),
    (48000, 2),
    (48000, 1),
    (96000, 1),
    (96000, 2),
]


def identify_chip(vid: int | None, pid: int | None) -> str | None:
    if vid is None or pid is None:
        return None
    if (vid, pid) in KNOWN_CHIPS:
        return KNOWN_CHIPS[(vid, pid)]
    if vid == 0x534D:
        return f"Chip MacroSilicon desconhecido (PID {pid:04X})"
    return None


def list_cameras() -> list:
    cameras = []
    for backend_name, backend in VIDEO_BACKENDS.items():
        for cam in enumerate_cameras(backend):
            cameras.append((backend_name, cam))
    return cameras


def print_cameras(cameras) -> None:
    print("=== Câmeras (UVC) ===")
    if not cameras:
        print("  nenhuma câmera encontrada.")
        return
    for backend_name, cam in cameras:
        vidpid = f"{cam.vid:04X}:{cam.pid:04X}" if cam.vid is not None else "?"
        chip = identify_chip(cam.vid, cam.pid)
        line = f"  [{backend_name}] índice={cam.index}  {cam.name!r}  VID:PID={vidpid}"
        if chip:
            line += f"  <- {chip}"
        print(line)


def print_audio_devices() -> None:
    print("\n=== Dispositivos de áudio (UAC) ===")
    hostapis = sd.query_hostapis()
    for idx, dev in enumerate(sd.query_devices()):
        hostapi_name = hostapis[dev["hostapi"]]["name"]
        kind = []
        if dev["max_input_channels"] > 0:
            kind.append(f"in={dev['max_input_channels']}ch")
        if dev["max_output_channels"] > 0:
            kind.append(f"out={dev['max_output_channels']}ch")
        print(
            f"  [{idx:2d}] {dev['name']!r}  ({hostapi_name})  "
            f"{' '.join(kind)}  taxa_padrao={dev['default_samplerate']:.0f}Hz"
        )


def decode_fourcc(value: float) -> str:
    v = int(value)
    chars = [(v >> (8 * i)) & 0xFF for i in range(4)]
    if all(32 <= c < 127 for c in chars):
        return "".join(chr(c) for c in chars)
    return f"0x{v & 0xFFFFFFFF:08X}"


@dataclass
class VideoProbeResult:
    backend: str
    fourcc_requested: str
    width_requested: int
    height_requested: int
    fps_requested: int
    opened: bool
    width_actual: int = 0
    height_actual: int = 0
    fourcc_actual: str = ""
    fps_measured: float = 0.0
    error: str = ""


def probe_video_format(
    index: int, backend_name: str, backend: int, fourcc: str, width: int, height: int, fps: int, frames_to_read: int = 30
) -> VideoProbeResult:
    result = VideoProbeResult(backend_name, fourcc, width, height, fps, opened=False)
    cap = cv2.VideoCapture(index, backend)
    try:
        if not cap.isOpened():
            result.error = "não abriu"
            return result
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, fps)

        ok, _ = cap.read()
        if not ok:
            result.error = "sem frames"
            return result

        start = time.perf_counter()
        read_ok = 0
        for _ in range(frames_to_read):
            ok, _ = cap.read()
            if ok:
                read_ok += 1
        elapsed = time.perf_counter() - start

        result.opened = True
        result.width_actual = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        result.height_actual = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        result.fourcc_actual = decode_fourcc(cap.get(cv2.CAP_PROP_FOURCC))
        result.fps_measured = read_ok / elapsed if elapsed > 0 else 0.0
    except cv2.error as exc:
        result.error = str(exc)
    finally:
        cap.release()
    return result


def probe_video_format_isolated(
    index: int, backend_name: str, fourcc: str, width: int, height: int, fps: int, timeout: float = 25.0
) -> VideoProbeResult:
    """Roda probe_video_format num subprocesso isolado, com timeout.

    Algumas combinações de formato deixam o DSHOW/MSMF travado dentro de
    cap.read() (a placa nunca entrega um frame). Isolar em subprocesso
    permite matar o processo sem perder o restante do diagnóstico.
    """
    cmd = [
        sys.executable,
        __file__,
        "--internal-probe-one",
        "--index", str(index),
        "--backend-name", backend_name,
        "--fourcc", fourcc,
        "--width", str(width),
        "--height", str(height),
        "--fps", str(fps),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    except subprocess.TimeoutExpired:
        result = VideoProbeResult(backend_name, fourcc, width, height, fps, opened=False)
        result.error = f"travou (sem resposta em {timeout:.0f}s, processo filho encerrado)"
        return result

    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            data = json.loads(line)
            return VideoProbeResult(**data)

    result = VideoProbeResult(backend_name, fourcc, width, height, fps, opened=False)
    result.error = f"subprocesso falhou (código {proc.returncode}): {proc.stderr.strip()[:200]}"
    return result


def run_video_probe(camera_index: int | None) -> None:
    print("\n=== Teste de formatos de vídeo ===")
    cameras = list_cameras()
    if camera_index is not None:
        cameras = [c for c in cameras if c[1].index == camera_index]
    if not cameras:
        print("  nenhuma câmera para testar.")
        return

    for backend_name, cam in cameras:
        print(f"\n--- {cam.name!r} (índice={cam.index}, backend={backend_name}) ---")
        for fourcc in FOURCCS:
            for width, height, fps in RESOLUTIONS:
                r = probe_video_format_isolated(cam.index, backend_name, fourcc, width, height, fps)
                if not r.opened:
                    print(f"  {fourcc} {width}x{height}@{fps} -> falhou ({r.error})")
                    continue
                print(
                    f"  {fourcc} {width}x{height}@{fps} -> "
                    f"obtido {r.width_actual}x{r.height_actual} {r.fourcc_actual} "
                    f"~{r.fps_measured:.1f} fps reais"
                )


def run_audio_probe(audio_index: int | None, record_seconds: float) -> None:
    print("\n=== Teste de formatos de áudio ===")
    devices = list(enumerate(sd.query_devices()))
    if audio_index is not None:
        devices = [(i, d) for i, d in devices if i == audio_index]
    devices = [(i, d) for i, d in devices if d["max_input_channels"] > 0]

    if not devices:
        print("  nenhum dispositivo de entrada para testar.")
        return

    for idx, dev in devices:
        print(f"\n--- [{idx}] {dev['name']!r} ---")
        for samplerate, channels in AUDIO_FORMATS:
            try:
                sd.check_input_settings(device=idx, samplerate=samplerate, channels=channels)
                print(f"  {samplerate} Hz, {channels} canal(is) -> OK")
            except Exception as exc:  # sounddevice levanta PortAudioError
                print(f"  {samplerate} Hz, {channels} canal(is) -> rejeitado ({exc})")

        if record_seconds > 0:
            record_channel_levels(idx, dev, record_seconds)


def record_channel_levels(idx: int, dev: dict, seconds: float) -> None:
    samplerate = int(dev["default_samplerate"])
    channels = min(dev["max_input_channels"], 2)
    print(f"  gravando {seconds:.1f}s a {samplerate} Hz / {channels} canal(is) para medir nível por canal...")
    try:
        audio = sd.rec(int(seconds * samplerate), samplerate=samplerate, channels=channels, device=idx, dtype="float32")
        sd.wait()
    except Exception as exc:
        print(f"  falha ao gravar: {exc}")
        return

    for ch in range(channels):
        column = audio[:, ch]
        rms = float(np.sqrt(np.mean(np.square(column))))
        peak = float(np.max(np.abs(column)))
        label = "L" if ch == 0 else "R" if ch == 1 else str(ch)
        print(f"    canal {label}: rms={rms:.4f}  pico={peak:.4f}")
    print("  (se o canal esperado 'L' tiver o nível mais baixo, os canais provavelmente estão invertidos)")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--probe-video", action="store_true", help="abre cada câmera e mede fps real por formato")
    parser.add_argument("--probe-audio", action="store_true", help="testa combinações de taxa/canais nos dispositivos de entrada")
    parser.add_argument("--camera-index", type=int, default=None, help="limita o teste de vídeo a um índice de câmera")
    parser.add_argument("--audio-index", type=int, default=None, help="limita o teste de áudio a um índice de dispositivo")
    parser.add_argument("--record", type=float, default=0.0, metavar="SEGUNDOS", help="grava N segundos e mede o nível de cada canal (requer --probe-audio)")

    # Usado internamente: roda um único teste de formato de vídeo isolado
    # num subprocesso, para que um formato que trava não pare o resto.
    parser.add_argument("--internal-probe-one", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--index", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--backend-name", type=str, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--fourcc", type=str, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--width", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--height", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--fps", type=int, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.internal_probe_one:
        result = probe_video_format(
            args.index, args.backend_name, VIDEO_BACKENDS[args.backend_name], args.fourcc, args.width, args.height, args.fps
        )
        print(json.dumps(asdict(result)))
        return

    print_cameras(list_cameras())
    print_audio_devices()

    if args.probe_video:
        run_video_probe(args.camera_index)

    if args.probe_audio:
        run_audio_probe(args.audio_index, args.record)

    if not args.probe_video and not args.probe_audio:
        print("\n(dica: use --probe-video e/ou --probe-audio para testar formatos de verdade)")


if __name__ == "__main__":
    sys.exit(main())
