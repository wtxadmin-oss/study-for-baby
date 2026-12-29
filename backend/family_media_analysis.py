"""Bounded, guardian-initiated local preview extraction.

Only caller-owned, validated media files are decoded. Neither source bytes nor
derived previews are sent to another service or persisted by this module.
"""
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import wave
from threading import BoundedSemaphore
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

FORMATS = {
    "video/mp4": "mov", "video/webm": "matroska",
    "audio/mpeg": "mp3", "audio/wav": "wav",
}
MAX_SECONDS = 3600
CLIP_SECONDS = 10
MAX_PIXELS = 3840 * 2160
MAX_OUTPUT = 1024 * 1024
TIMEOUT = 12
# Per-process bound; each invocation is synchronous and does not queue work.
SLOT = BoundedSemaphore(1)


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]


class PreviewRequest(AnalysisRequest):
    kind: Literal["frame", "audio"]
    start_seconds: float = Field(ge=0, le=MAX_SECONDS, allow_inf_nan=False)


def _run(binary: str, arguments: list[str], *, max_output: int=MAX_OUTPUT) -> bytes:
    executable = shutil.which(binary)
    if executable is None:
        raise HTTPException(503, "Local media tools unavailable; install FFmpeg and FFprobe.")
    try:
        # Forced demuxers, no network protocols, no shell, no stdin, a small
        # explicit output format, allocation/stream/thread caps and deadline.
        # The output is metadata or a single small frame/short mono WAV.
        result = subprocess.run([executable, *arguments], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=TIMEOUT, check=False,
                                env={key: value for key, value in os.environ.items()
                                     if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL"}})
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(422, "Local media processing exceeded its time limit.") from exc
    except OSError as exc:
        raise HTTPException(503, "Local media tools unavailable.") from exc
    if result.returncode or not 0 < len(result.stdout) <= max_output:
        raise HTTPException(422, "Unsupported, damaged or oversized media preview.")
    return result.stdout


def _input(path: Path, mime: str) -> list[str]:
    if mime not in FORMATS:
        raise HTTPException(422, "Only supported video and audio can be analyzed.")
    options = ["-protocol_whitelist", "file,pipe", "-f", FORMATS[mime],
               "-max_streams", "8", "-probesize", "5000000",
               "-analyzeduration", "5000000", "-threads", "1"]
    # The MOV demuxer supports external data references; deliberately disable
    # both forms (including local-file aliases).
    if mime == "video/mp4":
        options += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    return options + ["-i", str(path)]


def _probe(path: Path, mime: str) -> dict:
    data = _run("ffprobe", ["-v", "error", "-max_alloc", "67108864",
                           "-max_pixels", str(MAX_PIXELS), *_input(path, mime), "-show_entries",
                           "format=duration,start_time:stream=index,codec_type,codec_name,width,height,start_time:stream_disposition=attached_pic:stream_tags=language",
                           "-of", "json"])
    try:
        result = json.loads(data)
        duration = float(result["format"]["duration"])
        streams = result["streams"]
        video = next((s for s in streams if s["codec_type"] == "video"
                      and not s.get("disposition", {}).get("attached_pic")), None)
        audio = next((s for s in streams if s["codec_type"] == "audio"), None)
        if not math.isfinite(duration) or not 0 < duration <= MAX_SECONDS or not (video or audio):
            raise ValueError("Invalid duration or streams")
        if video and not 0 < int(video["width"]) * int(video["height"]) <= MAX_PIXELS:
            raise ValueError("Too many pixels")
        # Index is supplied by the demuxer, not the requester.
        video_index = int(video["index"]) if video else None
        audio_index = int(audio["index"]) if audio else None
    except (ValueError, TypeError, KeyError, StopIteration) as exc:
        raise HTTPException(422, "Media duration or stream metadata is unsupported.") from exc
    return {"duration_seconds": duration, "has_video": video is not None,
            "has_audio": audio is not None, "video_index": video_index,
            "audio_index": audio_index,
            "format_start":result["format"].get("start_time"),
            "audio_tracks":[{"index":int(s["index"]),"codec":s.get("codec_name","unknown"),
                "language":str(s.get("tags",{}).get("language","und"))[:24],
                "start_time":s.get("start_time")} for s in streams if s.get("codec_type")=="audio"],
            "caption_tracks":[{"index":int(s["index"]),"codec":s.get("codec_name","unknown"),
                "language":str(s.get("tags",{}).get("language","und"))[:24],
                "supported":s.get("codec_name") in {"mov_text","webvtt","subrip"}}
                for s in streams if s.get("codec_type")=="subtitle"]}


def _acquire():
    if not SLOT.acquire(blocking=False):
        raise HTTPException(429, "Local media processing is busy. Try again shortly.")


def analyze(path: Path, mime: str) -> dict:
    _acquire()
    try:
        result = _probe(path, mime)
        duration = result["duration_seconds"]
        # Suggested positions are approximate, not semantic highlights. There
        # is no transcript or evidence of language recognition.
        timestamps = sorted(set(round(duration * fraction, 3) for fraction in (0, .25, .5, .75)))
        timestamps = [x for x in timestamps if x < duration]
        return {key: result[key] for key in ("duration_seconds", "has_video", "has_audio")} | {
            "preview_timestamps_seconds": timestamps, "transcript_status": "not_generated",
            "processing": "local_only", "caption_tracks":result["caption_tracks"], "audio_tracks":result["audio_tracks"],
        }
    finally:
        SLOT.release()


def preview(path: Path, mime: str, request: PreviewRequest) -> tuple[bytes, str]:
    _acquire()
    try:
        meta = _probe(path, mime)
        if request.start_seconds >= meta["duration_seconds"]:
            raise HTTPException(422, "Preview start must precede the end of the media.")
        index = meta["video_index"] if request.kind == "frame" else meta["audio_index"]
        if index is None:
            raise HTTPException(422, "The requested media stream does not exist.")
        arguments = ["-v", "error", "-nostdin", "-max_alloc", "67108864",
                     "-max_pixels", str(MAX_PIXELS), "-ss", str(request.start_seconds),
                     *_input(path, mime), "-map", f"0:{index}", "-map_metadata", "-1",
                     "-map_chapters", "-1", "-threads", "1"]
        if request.kind == "frame":
            data = _run("ffmpeg", [*arguments, "-an", "-sn", "-dn", "-frames:v", "1",
                                   "-vf", "scale=640:360:force_original_aspect_ratio=decrease",
                                   "-c:v", "mjpeg", "-q:v", "5", "-f", "image2pipe", "pipe:1"])
            if not (data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")):
                raise HTTPException(422, "No decodable frame at this position.")
            return data, "image/jpeg"
        pcm = _run("ffmpeg", [*arguments, "-vn", "-sn", "-dn", "-t", str(CLIP_SECONDS),
                              "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                              "-f", "s16le", "pipe:1"])
        if len(pcm) % 2 or len(pcm) > CLIP_SECONDS * 16000 * 2:
            raise HTTPException(422, "Invalid decoded audio length.")
        # The WAV muxer needs a seekable output for actual RIFF lengths.
        # Build a correct small WAV in memory, instead of a streaming header
        # with unknown lengths (which may not play on some mobile browsers).
        output = io.BytesIO()
        with wave.open(output, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(pcm)
        return output.getvalue(), "audio/wav"
    finally:
        SLOT.release()
