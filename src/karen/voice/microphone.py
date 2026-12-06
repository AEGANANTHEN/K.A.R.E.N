"""Microphone discovery, selection, and validation for KAREN."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence


class MicrophoneError(RuntimeError):
    """Raised when querying, selecting, or validating an audio input device fails."""


class NoMicrophoneFoundError(MicrophoneError):
    """Raised when no audio input devices are available on the system."""


class DeviceNotFoundError(MicrophoneError):
    """Raised when a requested microphone ID or name cannot be matched."""


@dataclass(frozen=True, slots=True)
class AudioDeviceInfo:
    """Metadata describing an available audio input device."""

    id: int
    name: str
    max_input_channels: int
    default_sample_rate: float
    hostapi_name: str = ""
    is_default: bool = False


def _get_backend(backend: Any | None = None) -> Any:
    """Return the injected audio backend or import sounddevice lazily."""
    if backend is not None:
        return backend
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise MicrophoneError(
            "Audio backend 'sounddevice' is not installed in the active environment."
        ) from exc
    return sd


def list_input_devices(*, backend: Any | None = None) -> list[AudioDeviceInfo]:
    """Return all available audio input devices with IDs, names, and default flag."""
    sd = _get_backend(backend)
    try:
        raw_devices = sd.query_devices()
    except Exception as exc:
        raise MicrophoneError(f"Failed to query audio devices: {exc}") from exc

    try:
        raw_hostapis = list(sd.query_hostapis())
    except Exception:
        raw_hostapis = []

    default_input_id: int | None = None
    try:
        default_pair = getattr(getattr(sd, "default", None), "device", None)
        if default_pair is not None and len(default_pair) >= 1 and default_pair[0] is not None:
            candidate = int(default_pair[0])
            if candidate >= 0:
                default_input_id = candidate
    except (TypeError, ValueError):
        default_input_id = None

    devices: list[AudioDeviceInfo] = []
    for idx, raw in enumerate(raw_devices):
        max_in = int(raw.get("max_input_channels", 0))
        if max_in <= 0:
            continue
        dev_id = int(raw.get("index", idx))
        host_idx = raw.get("hostapi")
        host_name = ""
        if isinstance(host_idx, int) and 0 <= host_idx < len(raw_hostapis):
            host_name = str(raw_hostapis[host_idx].get("name", ""))
        devices.append(
            AudioDeviceInfo(
                id=dev_id,
                name=str(raw.get("name", f"Input Device {dev_id}")),
                max_input_channels=max_in,
                default_sample_rate=float(raw.get("default_samplerate", 16000.0)),
                hostapi_name=host_name,
                is_default=(dev_id == default_input_id),
            )
        )
    return devices


def get_default_input_device(*, backend: Any | None = None) -> AudioDeviceInfo | None:
    """Return the default audio input device, or None if no microphones exist."""
    devices = list_input_devices(backend=backend)
    if not devices:
        return None
    for dev in devices:
        if dev.is_default:
            return dev
    return devices[0]


def select_input_device(
    device: int | str | None = None,
    *,
    backend: Any | None = None,
) -> AudioDeviceInfo:
    """Select an available microphone by ID, name, or system default."""
    devices = list_input_devices(backend=backend)
    if not devices:
        raise NoMicrophoneFoundError(
            "No audio input devices (microphones) were detected on this system."
        )

    if device is None or (isinstance(device, str) and not device.strip()):
        default_dev = next((d for d in devices if d.is_default), None)
        return default_dev if default_dev is not None else devices[0]

    if isinstance(device, bool):
        raise ValueError("device must be an integer ID, device name, or None")

    if isinstance(device, int) or (isinstance(device, str) and device.strip().isdigit()):
        target_id = int(device)
        for dev in devices:
            if dev.id == target_id:
                return dev
        raise DeviceNotFoundError(
            f"Microphone with device ID {target_id} was not found among available input devices."
        )

    query = device.strip().lower()
    exact = [d for d in devices if d.name.lower() == query]
    if exact:
        return exact[0]
    partial = [d for d in devices if query in d.name.lower()]
    if partial:
        return partial[0]

    raise DeviceNotFoundError(
        f"No microphone matching {device!r} was found among available input devices."
    )


def validate_input_device(
    device: int | str | None = None,
    *,
    sample_rate: int = 16000,
    channels: int = 1,
    backend: Any | None = None,
) -> AudioDeviceInfo:
    """Validate that a microphone exists and supports the requested audio format."""
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate!r}")
    if channels not in (1, 2):
        raise ValueError(f"channels must be 1 or 2, got {channels!r}")

    sd = _get_backend(backend)
    selected = select_input_device(device, backend=sd)
    if channels > selected.max_input_channels:
        raise MicrophoneError(
            f"Microphone '{selected.name}' (id={selected.id}) supports at most "
            f"{selected.max_input_channels} input channel(s), requested {channels}."
        )

    check_fn = getattr(sd, "check_input_settings", None)
    if callable(check_fn):
        try:
            check_fn(
                device=selected.id,
                samplerate=sample_rate,
                channels=channels,
                dtype="int16",
            )
        except Exception as exc:
            raise MicrophoneError(
                f"Microphone '{selected.name}' (id={selected.id}) failed format validation "
                f"({sample_rate}Hz, {channels}ch, int16): {exc}"
            ) from exc

    return selected


def format_device_table(devices: Sequence[AudioDeviceInfo]) -> str:
    """Format available input devices for readable console display."""
    if not devices:
        return "No audio input devices found."
    lines = ["ID  | Default | Channels | SampleRate | HostAPI | Name"]
    lines.append("-" * 76)
    for dev in devices:
        default_mark = "YES" if dev.is_default else "no"
        host = dev.hostapi_name or "-"
        lines.append(
            f"{dev.id:<3} | {default_mark:<7} | {dev.max_input_channels:<8} | "
            f"{int(dev.default_sample_rate):<10} | {host:<7} | {dev.name}"
        )
    return "\n".join(lines)
