import argparse
import os
from typing import Optional

from pydub import AudioSegment


def convert_file(
    input_path: str,
    output_path: str,
    sample_rate: int,
    channels: str,
    normalize: bool,
) -> None:
    """
    Convert a single audio file to WAV (16‑bit PCM) with the given settings.
    """
    audio = AudioSegment.from_file(input_path)

    if sample_rate:
        audio = audio.set_frame_rate(sample_rate)

    channels_lower = channels.lower()
    if channels_lower not in {"mono", "stereo"}:
        raise ValueError("channels must be 'mono' or 'stereo'")

    audio = audio.set_channels(1 if channels_lower == "mono" else 2)

    if normalize:
        audio = audio.normalize()

    # Ensure 16‑bit PCM
    audio = audio.set_sample_width(2)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    audio.export(output_path, format="wav")


def convert_folder(
    input_dir: str,
    output_dir: str,
    sample_rate: int,
    channels: str,
    normalize: bool,
) -> None:
    """
    Walk the input directory, converting all .m4a files to WAV in the output directory.
    Directory structure is preserved.
    """
    input_dir = os.path.abspath(input_dir)
    output_dir = os.path.abspath(output_dir)

    for root, _dirs, files in os.walk(input_dir):
        rel_root = os.path.relpath(root, input_dir)
        target_root = (
            output_dir if rel_root == os.curdir else os.path.join(output_dir, rel_root)
        )

        for name in files:
            if not name.lower().endswith(".m4a"):
                continue

            src = os.path.join(root, name)
            base, _ext = os.path.splitext(name)
            dst = os.path.join(target_root, base + ".wav")

            print(f"Converting {src!r} -> {dst!r}")
            convert_file(
                input_path=src,
                output_path=dst,
                sample_rate=sample_rate,
                channels=channels,
                normalize=normalize,
            )


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert all .m4a files in a folder (recursively) to WAV (PCM 16‑bit)."
    )
    parser.add_argument(
        "input_dir",
        help="Path to the input directory containing .m4a files.",
    )
    parser.add_argument(
        "output_dir",
        help="Path to the output directory where WAV files will be written.",
    )
    parser.add_argument(
        "--sample-rate",
        type=int,
        default=44100,
        help="Target sample rate in Hz (default: 44100).",
    )
    parser.add_argument(
        "--channels",
        choices=["mono", "stereo"],
        default="stereo",
        help="Target channel layout (default: stereo).",
    )
    parser.add_argument(
        "--normalize",
        action="store_true",
        help="Normalize audio loudness before export.",
    )

    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)

    if not os.path.isdir(args.input_dir):
        raise SystemExit(f"Input directory does not exist: {args.input_dir!r}")

    os.makedirs(args.output_dir, exist_ok=True)

    convert_folder(
        input_dir=args.input_dir,
        output_dir=args.output_dir,
        sample_rate=args.sample_rate,
        channels=args.channels,
        normalize=args.normalize,
    )


if __name__ == "__main__":
    main()

