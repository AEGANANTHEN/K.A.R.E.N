"""Interactive manual microphone test for Windows 11 hardware verification.

Lists available microphones, asks for explicit user consent before recording
a short 2-second test WAV clip into a temporary directory, validates the WAV
file, and deletes the temporary recording on completion.
"""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karen.config import load_config  # noqa: E402
from karen.voice import (  # noqa: E402
    AudioRecorder,
    cleanup_recording,
    format_device_table,
    list_input_devices,
)


def main() -> int:
    devices = list_input_devices()
    print("=== Detected Audio Input Devices ===")
    print(format_device_table(devices))
    if not devices:
        print("No microphones found. Exiting safely.")
        return 1

    answer = input("\nRecord a 2-second test clip to a temporary WAV file? [y/N]: ").strip().lower()
    if answer not in ("y", "yes"):
        print("Recording cancelled by user. Microphone was not activated.")
        return 0

    cfg = load_config()
    with tempfile.TemporaryDirectory() as tmp_dir:
        out_wav = Path(tmp_dir) / "manual_mic_test.wav"
        recorder = AudioRecorder.from_config(cfg)
        print("Recording for 2.0 seconds...")
        result = recorder.record(
            duration_seconds=2.0,
            output_path=out_wav,
            explicit_user_consent=True,
        )
        print(
            f"Recorded {result.frame_count} frames ({result.duration_seconds:.2f}s, "
            f"{result.file_size_bytes} bytes) on '{result.device.name}'."
        )
        removed = cleanup_recording(result.file_path)
        print(f"Temporary test recording cleaned up: {removed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
