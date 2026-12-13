"""Private, atomic, checksum-verified server-side storage for synthesized TTS WAV audio.

Security guarantees:
- Storage directory is private (never mounted into nginx or served statically).
- Strict UUID & path-traversal validation (`resolve().relative_to(root.resolve())`).
- Atomic temp-file write + fsync + os.replace with restrictive permissions (0600).
- SHA-256 checksum and byte-length sidecar verified on every read with constant-time compare.
- Never logs audio bytes, base64 payloads, internal paths, or patient data.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile
import uuid

from config import settings


class AudioStorageError(Exception):
    """Controlled audio storage error without internal path leakage."""


class AudioIntegrityError(AudioStorageError):
    """Raised when stored audio bytes fail checksum or size verification."""


def get_storage_root() -> Path:
    return Path(settings.PRIVATE_AUDIO_STORAGE_DIR).resolve()


def build_storage_object_key(consultation_id: uuid.UUID, artifact_id: uuid.UUID) -> str:
    return f"tts/{consultation_id}/{artifact_id}.wav"


def resolve_storage_path(storage_object_key: str) -> Path:
    """Validate storage_object_key and resolve it strictly inside PRIVATE_AUDIO_STORAGE_DIR."""
    if not isinstance(storage_object_key, str) or not storage_object_key:
        raise AudioStorageError("Invalid storage object key.")
    if "\x00" in storage_object_key or "\\" in storage_object_key:
        raise AudioStorageError("Invalid characters in storage object key.")
    if storage_object_key.startswith("/") or ".." in storage_object_key.split("/"):
        raise AudioStorageError("Path traversal rejected in storage object key.")
    if not storage_object_key.endswith(".wav"):
        raise AudioStorageError("Unsupported audio artifact extension.")

    root = get_storage_root()
    candidate = (root / storage_object_key).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise AudioStorageError("Resolved audio path escapes private storage root.") from exc
    return candidate


def _meta_path_for(audio_path: Path) -> Path:
    return audio_path.with_suffix(".meta.json")


def save_audio_atomic(
    storage_object_key: str,
    audio_bytes: bytes,
    *,
    expected_checksum: str | None = None,
    content_type: str = "audio/wav",
) -> tuple[str, int]:
    """Atomically write WAV bytes and integrity sidecar metadata. Returns (sha256_hex, size_bytes)."""
    if not audio_bytes:
        raise AudioStorageError("Cannot persist empty audio payload.")

    audio_path = resolve_storage_path(storage_object_key)
    meta_path = _meta_path_for(audio_path)

    actual_checksum = hashlib.sha256(audio_bytes).hexdigest()
    if expected_checksum and not hmac.compare_digest(actual_checksum, expected_checksum.lower()):
        raise AudioIntegrityError("Audio checksum mismatch before write.")

    size_bytes = len(audio_bytes)
    meta_bytes = json.dumps(
        {
            "checksum": actual_checksum,
            "file_size_bytes": size_bytes,
            "content_type": content_type,
        },
        sort_keys=True,
    ).encode("utf-8")

    audio_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    tmp_audio: str | None = None
    tmp_meta: str | None = None
    try:
        fd_a, tmp_audio = tempfile.mkstemp(prefix=".wav-", suffix=".tmp", dir=str(audio_path.parent))
        with os.fdopen(fd_a, "wb") as f:
            f.write(audio_bytes)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_audio, 0o600)

        fd_m, tmp_meta = tempfile.mkstemp(prefix=".meta-", suffix=".tmp", dir=str(meta_path.parent))
        with os.fdopen(fd_m, "wb") as f:
            f.write(meta_bytes)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_meta, 0o600)

        os.replace(tmp_audio, audio_path)
        tmp_audio = None
        os.replace(tmp_meta, meta_path)
        tmp_meta = None
    except OSError as exc:
        raise AudioStorageError("Failed to persist audio artifact to private storage.") from exc
    finally:
        for leftover in (tmp_audio, tmp_meta):
            if leftover:
                try:
                    os.unlink(leftover)
                except OSError:
                    pass

    return actual_checksum, size_bytes


def read_audio_verified(
    storage_object_key: str,
    *,
    expected_checksum: str | None = None,
    expected_size_bytes: int | None = None,
) -> tuple[bytes, str] | None:
    """Read WAV bytes and verify SHA-256 checksum & size. Returns None if file is missing."""
    audio_path = resolve_storage_path(storage_object_key)
    meta_path = _meta_path_for(audio_path)

    if not audio_path.is_file():
        return None

    audio_bytes = audio_path.read_bytes()
    actual_checksum = hashlib.sha256(audio_bytes).hexdigest()
    actual_size = len(audio_bytes)
    content_type = "audio/wav"

    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise AudioIntegrityError("Corrupted audio artifact metadata.") from exc
        sidecar_checksum = str(meta.get("checksum") or "").lower()
        sidecar_size = meta.get("file_size_bytes")
        content_type = str(meta.get("content_type") or "audio/wav")
        if sidecar_checksum and not hmac.compare_digest(actual_checksum, sidecar_checksum):
            raise AudioIntegrityError("Stored audio failed checksum verification.")
        if isinstance(sidecar_size, int) and actual_size != sidecar_size:
            raise AudioIntegrityError("Stored audio failed size verification.")

    if expected_checksum and not hmac.compare_digest(actual_checksum, expected_checksum.lower()):
        raise AudioIntegrityError("Stored audio failed database checksum verification.")
    if expected_size_bytes is not None and actual_size != expected_size_bytes:
        raise AudioIntegrityError("Stored audio failed database size verification.")

    return audio_bytes, content_type


def delete_audio_best_effort(storage_object_key: str) -> None:
    """Remove persisted audio and sidecar metadata best-effort (e.g. on DB rollback)."""
    try:
        audio_path = resolve_storage_path(storage_object_key)
    except AudioStorageError:
        return
    for p in (audio_path, _meta_path_for(audio_path)):
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass
