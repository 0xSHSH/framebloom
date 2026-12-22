"""
Audio helpers for scene-first narration generation and media stitching.

Flow:
1) Generate scene narration audio from transcription (speech if possible, fallback silence)
2) Measure real duration with ffprobe
3) Mux each scene video with its narration
4) Normalize clips and concat into final MP4
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable

import structlog

log: structlog.BoundLogger = structlog.get_logger(__name__)

FFMPEG_BIN = os.getenv("FFMPEG_BIN", "ffmpeg")
FFPROBE_BIN = os.getenv("FFPROBE_BIN", "ffprobe")
DEFAULT_WPM = int(os.getenv("AUDIO_ESTIMATE_WPM", "145"))
SAY_BIN = os.getenv("SAY_BIN", "/usr/bin/say")


def estimate_duration_seconds(transcription: str, wpm: int = DEFAULT_WPM) -> float:
    words = max(1, len((transcription or "").split()))
    sec = (words / max(80, wpm)) * 60.0
    return max(1.5, min(sec, 60.0))


def _run(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        logs = (result.stdout + "\n" + result.stderr).strip()
        return result.returncode, logs
    except Exception as exc:
        return 1, str(exc)


def probe_duration_sec(media_path: str) -> float:
    cmd = [
        FFPROBE_BIN,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        media_path,
    ]
    rc, out = _run(cmd, timeout=30)
    if rc != 0:
        raise RuntimeError(f"ffprobe failed: {out[-400:]}")
    try:
        return float(out.strip().splitlines()[-1])
    except Exception as exc:
        raise RuntimeError(f"Could not parse duration from ffprobe output: {out}") from exc


def _escape_flite_text(text: str) -> str:
    # ffmpeg flite filter uses single quotes; keep this conservative.
    return (text or "").replace("\\", " ").replace("'", " ").replace("\n", " ").strip()


def _generate_speech_flite(transcription: str, output_audio_path: str) -> tuple[bool, str]:
    text = _escape_flite_text(transcription)[:800]
    if not text:
        text = "Scene narration."
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"flite=text='{text}':voice=slt",
        "-ar",
        "44100",
        "-ac",
        "1",
        output_audio_path,
    ]
    rc, logs = _run(cmd, timeout=120)
    ok = rc == 0 and Path(output_audio_path).exists()
    return ok, logs


def _generate_speech_say(transcription: str, output_audio_path: str) -> tuple[bool, str]:
    if not Path(SAY_BIN).exists():
        return False, "say binary not available"

    text = (transcription or "").replace("\n", " ").strip()[:1200]
    if not text:
        text = "Scene narration."

    with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as tmp:
        aiff_path = Path(tmp.name)

    say_cmd = [
        SAY_BIN,
        "-v",
        os.getenv("MACOS_TTS_VOICE", "Samantha"),
        "-r",
        os.getenv("MACOS_TTS_RATE", "182"),
        "-o",
        str(aiff_path),
        text,
    ]
    say_rc, say_logs = _run(say_cmd, timeout=120)
    if say_rc != 0 or not aiff_path.exists():
        aiff_path.unlink(missing_ok=True)
        return False, say_logs

    ffmpeg_cmd = [
        FFMPEG_BIN,
        "-y",
        "-i",
        str(aiff_path),
        "-af",
        "volume=2.0",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        output_audio_path,
    ]
    ffmpeg_rc, ffmpeg_logs = _run(ffmpeg_cmd, timeout=120)
    aiff_path.unlink(missing_ok=True)
    ok = ffmpeg_rc == 0 and Path(output_audio_path).exists()
    return ok, (say_logs + "\n" + ffmpeg_logs).strip()


def _generate_silence(duration_sec: float, output_audio_path: str) -> tuple[bool, str]:
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=mono",
        "-t",
        f"{duration_sec:.3f}",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        output_audio_path,
    ]
    rc, logs = _run(cmd, timeout=60)
    ok = rc == 0 and Path(output_audio_path).exists()
    return ok, logs


def generate_scene_audio(transcription: str, output_audio_path: str) -> dict:
    """
    Generate audio for a scene.
    Prefers speech generation via ffmpeg+flite, then falls back to silence.
    """
    out = Path(output_audio_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    say_ok, say_logs = _generate_speech_say(transcription, str(out))
    if say_ok:
        duration = probe_duration_sec(str(out))
        return {
            "audio_path": str(out),
            "duration_sec": max(0.5, duration),
            "backend": "say",
            "logs": say_logs[-2000:],
        }

    speech_ok, speech_logs = _generate_speech_flite(transcription, str(out))
    if speech_ok:
        duration = probe_duration_sec(str(out))
        return {
            "audio_path": str(out),
            "duration_sec": max(0.5, duration),
            "backend": "flite",
            "logs": (say_logs + "\n" + speech_logs)[-3000:],
        }

    est = estimate_duration_seconds(transcription)
    silent_ok, silent_logs = _generate_silence(est, str(out))
    if silent_ok:
        duration = probe_duration_sec(str(out))
        return {
            "audio_path": str(out),
            "duration_sec": max(0.5, duration),
            "backend": "silence_fallback",
            "logs": (say_logs + "\n" + speech_logs + "\n" + silent_logs)[-3000:],
        }

    raise RuntimeError(
        "Audio generation failed."
        f"\n\nsay logs:\n{say_logs[-800:]}"
        f"\n\nflite logs:\n{speech_logs[-800:]}"
        f"\n\nsilence logs:\n{silent_logs[-800:]}"
    )


def mux_video_with_audio(video_path: str, audio_path: str, output_path: str) -> str:
    """
    Re-encode to stable MP4 output and cap to shortest stream.
    """
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-i",
        video_path,
        "-i",
        audio_path,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-shortest",
        output_path,
    ]
    rc, logs = _run(cmd, timeout=180)
    if rc != 0 or not Path(output_path).exists():
        raise RuntimeError(f"Failed muxing video+audio: {logs[-1200:]}")
    return output_path


def normalize_clip_for_concat(input_path: str, output_path: str) -> str:
    """
    Normalize encoding so clips from different renderers can be safely concatenated.
    """
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-i",
        input_path,
        "-vf",
        "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "2",
        output_path,
    ]
    rc, logs = _run(cmd, timeout=180)
    if rc != 0 or not Path(output_path).exists():
        raise RuntimeError(f"Failed normalizing clip: {logs[-1200:]}")
    return output_path


def concat_clips(clips: Iterable[str], output_path: str) -> str:
    """
    Concatenate already-normalized clips using concat demuxer and stream-copy.
    """
    clip_list = [str(Path(c).resolve()) for c in clips if c]
    if not clip_list:
        raise RuntimeError("No clips provided for concatenation")

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tmp:
        concat_file = Path(tmp.name)
        for clip in clip_list:
            tmp.write(f"file '{clip}'\n")

    cmd = [
        FFMPEG_BIN,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-c",
        "copy",
        output_path,
    ]
    rc, logs = _run(cmd, timeout=180)
    concat_file.unlink(missing_ok=True)
    if rc != 0 or not Path(output_path).exists():
        raise RuntimeError(f"Failed concatenating clips: {logs[-1200:]}")
    return output_path
