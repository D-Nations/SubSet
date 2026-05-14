import json
import subprocess
import sys
from pathlib import Path

from src.constants import FFMPEG_INSTALL_HINTS, TEXT_CODECS


def check_ffmpeg() -> None:
    """Raise RuntimeError with install instructions if ffmpeg or ffprobe are missing."""
    hint = FFMPEG_INSTALL_HINTS.get(sys.platform, "sudo apt install ffmpeg  (or your distro's package manager)")
    for tool in ("ffmpeg", "ffprobe"):
        try:
            subprocess.run([tool, "-version"], capture_output=True, check=False)
        except FileNotFoundError:
            raise RuntimeError(f"{tool} not found on PATH.\n\nInstall ffmpeg: {hint}") from None


def list_subtitle_streams(video_path: str | Path) -> list[dict]:
    """Return subtitle stream info dicts for a video file using ffprobe."""
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", "-select_streams", "s", str(video_path)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0 or not result.stdout:
        return []
    streams = json.loads(result.stdout).get("streams", [])
    return [s for s in streams if s.get("codec_name") in TEXT_CODECS]


def remux_subtitles(video_path: str | Path, subtitle_path: str | Path, lang_iso3: str) -> Path:
    """Mux translated subtitle into a copy of the video container. Returns path to remuxed file."""
    video = Path(video_path)
    sub = Path(subtitle_path)
    output = video.with_name(f"{video.stem}.{lang_iso3}{video.suffix}")
    result = subprocess.run(
        [
            "ffmpeg",
            "-i",
            str(video),
            "-i",
            str(sub),
            "-map",
            "0",
            "-map",
            "1",
            "-c",
            "copy",
            "-metadata:s:s:0",
            f"language={lang_iso3}",
            "-y",
            str(output),
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Remux failed: {result.stderr.decode(errors='replace')}")
    return output


def extract_subtitles(video_path: str | Path, stream_index: int = 0) -> Path | None:
    """Extract a subtitle stream from a video to a .srt file beside it.

    Returns path to the extracted .srt, or None if extraction failed.
    Requires ffmpeg on PATH.
    """
    video = Path(video_path)
    output = video.with_suffix(".srt")

    result = subprocess.run(
        ["ffmpeg", "-i", str(video), "-map", f"0:{stream_index}", "-c:s", "srt", "-y", str(output)],
        capture_output=True,
        check=False,
    )

    if result.returncode == 0 and output.exists() and output.stat().st_size > 0:
        return output
    return None
