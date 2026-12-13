import io
import struct
import wave
from typing import Optional, Protocol

import mutagen

from services.exceptions import AudioValidationError


class _ChunkReadableUpload(Protocol):
    async def read(self, size: int = -1) -> bytes: ...


async def read_bounded_upload(
    upload: _ChunkReadableUpload,
    max_bytes: int,
    chunk_size: int = 65536,
) -> bytes:
    """Read an uploaded audio stream in bounded chunks, failing fast before unbounded RAM growth."""
    if max_bytes <= 0:
        raise AudioValidationError("Configured upload byte limit must be positive.")

    buf = bytearray()
    read_size = min(chunk_size, max_bytes + 1)
    while True:
        chunk = await upload.read(read_size)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            buf.clear()
            max_mb = max(1, max_bytes // (1024 * 1024))
            raise AudioValidationError(
                f"Audio file exceeds the maximum allowed size of {max_mb} MB."
            )

    if not buf:
        raise AudioValidationError("Uploaded audio file is empty.")

    return bytes(buf)


def _read_ebml_vint(data: bytes, pos: int, mask_first_bit: bool = True) -> tuple[int, int, bool]:
    if pos >= len(data):
        raise ValueError("Unexpected EOF reading EBML vint")
    first = data[pos]
    if first == 0:
        raise ValueError("Invalid EBML vint leading zero")

    length = 1
    mask = 0x80
    while not (first & mask):
        length += 1
        mask >>= 1
        if length > 8:
            raise ValueError("EBML vint length > 8")

    if pos + length > len(data):
        raise ValueError("Truncated EBML vint")

    value = first & (mask - 1) if mask_first_bit else first
    for i in range(1, length):
        value = (value << 8) | data[pos + i]

    is_unknown = mask_first_bit and value == ((1 << (7 * length)) - 1)
    return value, pos + length, is_unknown


def _inspect_webm_duration(audio_bytes: bytes) -> Optional[float]:
    """
    Extract duration in seconds from WebM/Matroska EBML bytes.
    Supports both finalized WebM (Info.Duration 0x4489) and streaming MediaRecorder WebM
    (scanning Cluster Timecode 0xE7 + SimpleBlock/Block timestamps).
    """
    if not audio_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        raise AudioValidationError("Malformed WebM audio: missing EBML header.")

    timecode_scale = 1_000_000  # Matroska default: 1ms in nanoseconds
    duration_units: Optional[float] = None
    max_cluster_ts: Optional[int] = None
    current_cluster_ts = 0

    # Master/container elements we descend into
    containers = {
        0x1A45DFA3,  # EBML
        0x18538067,  # Segment
        0x1549A966,  # Info
        0x1F43B675,  # Cluster
        0x1654AE6B,  # Tracks
        0xA0,        # BlockGroup
    }

    pos = 0
    limit = len(audio_bytes)
    while pos < limit:
        try:
            elem_id, pos_after_id, _ = _read_ebml_vint(audio_bytes, pos, mask_first_bit=False)
            elem_size, pos_after_size, is_unknown = _read_ebml_vint(
                audio_bytes, pos_after_id, mask_first_bit=True
            )
        except ValueError:
            break

        if elem_id in containers:
            pos = pos_after_size
            continue

        if is_unknown:
            break

        data_end = pos_after_size + elem_size
        if data_end > limit:
            break

        payload = audio_bytes[pos_after_size:data_end]
        if elem_id == 0x2AD7B1 and 1 <= len(payload) <= 8:
            timecode_scale = int.from_bytes(payload, "big")
        elif elem_id == 0x4489:
            if len(payload) == 4:
                duration_units = struct.unpack(">f", payload)[0]
            elif len(payload) == 8:
                duration_units = struct.unpack(">d", payload)[0]
            if duration_units is not None:
                return (duration_units * timecode_scale) / 1_000_000_000.0
        elif elem_id == 0xE7 and 1 <= len(payload) <= 8:
            current_cluster_ts = int.from_bytes(payload, "big")
            if max_cluster_ts is None or current_cluster_ts > max_cluster_ts:
                max_cluster_ts = current_cluster_ts
        elif elem_id in (0xA3, 0xA1) and len(payload) >= 4:
            # SimpleBlock (0xA3) / Block (0xA1): track_vint + int16 relative timecode
            try:
                _, after_track, _ = _read_ebml_vint(payload, 0, mask_first_bit=True)
                if after_track + 2 <= len(payload):
                    rel_ts = struct.unpack(">h", payload[after_track : after_track + 2])[0]
                    abs_ts = max(0, current_cluster_ts + rel_ts)
                    if max_cluster_ts is None or abs_ts > max_cluster_ts:
                        max_cluster_ts = abs_ts
            except ValueError:
                pass

        pos = data_end

    if max_cluster_ts is not None:
        return max(0.05, (max_cluster_ts * timecode_scale) / 1_000_000_000.0)

    return None


def inspect_audio_duration_seconds(audio_bytes: bytes, normalized_mime: str) -> float:
    """
    Inspect actual audio duration from container/header bytes.
    Raises AudioValidationError if the audio is malformed or unreadable.
    """
    if normalized_mime in ("audio/wav", "audio/x-wav", "audio/wave"):
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wav_file:
                frames = wav_file.getnframes()
                rate = wav_file.getframerate()
                if rate <= 0 or frames <= 0:
                    raise AudioValidationError("Malformed WAV audio: invalid frame rate or empty frames.")
                return frames / float(rate)
        except AudioValidationError:
            raise
        except Exception as exc:
            raise AudioValidationError("Malformed WAV audio file.") from exc

    if normalized_mime == "audio/webm":
        duration = _inspect_webm_duration(audio_bytes)
        if duration is None or duration <= 0:
            raise AudioValidationError(
                "Unable to determine WebM audio duration. Ensure the recording is a valid non-empty WebM clip."
            )
        return duration

    # MP3, OGG, FLAC, MP4/M4A via mutagen
    try:
        parsed = mutagen.File(io.BytesIO(audio_bytes))
        if parsed is None or not getattr(parsed, "info", None) or not getattr(parsed.info, "length", None):
            raise AudioValidationError(
                f"Malformed or unsupported audio stream for MIME type '{normalized_mime}'."
            )
        return float(parsed.info.length)
    except AudioValidationError:
        raise
    except Exception as exc:
        raise AudioValidationError(
            f"Unable to inspect audio metadata for MIME type '{normalized_mime}'."
        ) from exc
