import asyncio
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

import httpx
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError
from sarvamai.speech_to_text_job.job import SpeechToTextJob

from config import settings
from schemas.speech import SpeechTranscriptionResponse, TranscriptSegment
from services.exceptions import (
    ProviderAuthError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from services.speech.base import SpeechToTextProvider
from services.speech.sarvam_stt import LANGUAGE_CODE_MAP, SarvamSTTProvider


def _format_neutral_speaker(raw_speaker: Any) -> Optional[str]:
    if raw_speaker is None:
        return None
    text = str(raw_speaker).strip()
    if not text:
        return None
    match = re.search(r"(\d+)$", text)
    if match:
        num = int(match.group(1))
        return f"Speaker {num:02d}"
    return text


class SarvamBatchSTTProvider(SpeechToTextProvider):
    """Sarvam Saaras v4 Batch STT integration with speaker diarization & segment timestamps."""

    MODEL = "saaras:v4"

    def __init__(
        self,
        api_key: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        poll_interval_seconds: float = 3.0,
    ):
        self.api_key = (api_key if api_key is not None else settings.SARVAM_API_KEY).strip()
        self.timeout_seconds = timeout_seconds or settings.PROVIDER_TIMEOUT_SECONDS
        self.poll_interval_seconds = poll_interval_seconds

    @classmethod
    def parse_diarized_output(
        cls,
        payload: dict[str, Any],
        default_language: str,
        duration_seconds: Optional[float],
        job_id: Optional[str],
    ) -> SpeechTranscriptionResponse:
        if not isinstance(payload, dict):
            raise ProviderResponseError("Sarvam Batch STT output JSON is malformed.")

        raw_transcript = (payload.get("transcript") or "").strip()
        detected_language = payload.get("language_code") or default_language

        segments: list[TranscriptSegment] = []

        diarized_obj = payload.get("diarized_transcript")
        raw_entries: list[dict[str, Any]] = []
        if isinstance(diarized_obj, dict) and isinstance(diarized_obj.get("entries"), list):
            raw_entries = diarized_obj["entries"]
        elif isinstance(payload.get("segments"), list):
            raw_entries = payload["segments"]

        for idx, entry in enumerate(raw_entries):
            if not isinstance(entry, dict):
                continue
            seg_text = (entry.get("transcript") or entry.get("text") or "").strip()
            if not seg_text:
                continue

            raw_start = entry.get("start_time_seconds", entry.get("start"))
            raw_end = entry.get("end_time_seconds", entry.get("end"))
            start_time = float(raw_start) if raw_start is not None else None
            end_time = float(raw_end) if raw_end is not None else None
            speaker_id = _format_neutral_speaker(entry.get("speaker_id", entry.get("speaker")))

            try:
                segments.append(
                    TranscriptSegment(
                        segment_id=f"seg-{idx + 1:03d}",
                        speaker_id=speaker_id,
                        start_time=start_time,
                        end_time=end_time,
                        text=seg_text,
                    )
                )
            except ValueError as exc:
                raise ProviderResponseError(
                    f"Sarvam Batch STT returned invalid segment timestamps or text: {exc}"
                ) from exc

        # Ensure chronological ordering when start_time is available
        if segments and all(seg.start_time is not None for seg in segments):
            segments.sort(key=lambda s: s.start_time or 0.0)

        if not raw_transcript and segments:
            raw_transcript = " ".join(seg.text for seg in segments)

        if not raw_transcript:
            raise ProviderResponseError("Sarvam Batch STT returned an empty transcript.")

        diarization_available = any(seg.speaker_id is not None for seg in segments)
        timestamps_available = any(
            seg.start_time is not None and seg.end_time is not None for seg in segments
        )
        limitation_note: Optional[str] = None
        if not segments:
            limitation_note = (
                "Provider returned a flat transcript without speaker diarization or segment timestamps."
            )
        elif not diarization_available:
            limitation_note = (
                "Segment timestamps were returned, but speaker IDs were not provided by the STT output."
            )

        return SpeechTranscriptionResponse(
            transcript=raw_transcript,
            detected_language=detected_language,
            provider="sarvam:saaras-v4-batch",
            processing_mode="live",
            processing_status="completed",
            duration_seconds=round(duration_seconds, 2) if duration_seconds is not None else None,
            job_id=job_id,
            segments=segments,
            diarization_available=diarization_available,
            timestamps_available=timestamps_available,
            limitation_note=limitation_note,
        )

    async def submit_job(
        self,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language_preference: str = "auto",
        duration_seconds: Optional[float] = None,
    ) -> tuple[str, float]:
        normalized_mime, verified_duration = SarvamSTTProvider.validate_audio_input(
            audio_bytes,
            content_type,
            duration_seconds,
            max_duration_seconds=settings.MAX_CONSULTATION_DURATION_SECONDS,
            max_bytes=settings.MAX_BATCH_UPLOAD_BYTES,
        )

        if not self.api_key:
            raise ProviderNotConfiguredError(
                "SARVAM_API_KEY is not configured. Set SARVAM_API_KEY in the backend environment to enable batch speech recognition."
            )

        sarvam_lang = LANGUAGE_CODE_MAP.get(language_preference, "unknown")
        suffix = os.path.splitext(filename or "consultation.webm")[1] or ".webm"
        temp_path: Optional[str] = None

        def _create_upload_and_start(path: str) -> str:
            client = SarvamAI(
                api_subscription_key=self.api_key,
                timeout=self.timeout_seconds,
            )
            job = client.speech_to_text_job.create_job(
                model=self.MODEL,
                mode="codemix",
                with_diarization=True,
                with_timestamps=True,
                timestamp_granularity="segment",
                language_code=sarvam_lang,
            )
            uploaded = job.upload_files(file_paths=[path], timeout=max(60.0, self.timeout_seconds))
            if not uploaded:
                raise ProviderResponseError("Failed to upload audio file to Sarvam Batch STT.")
            job.start()
            return job.job_id

        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(audio_bytes)
                temp_path = tmp.name

            sarvam_job_id = await asyncio.to_thread(_create_upload_and_start, temp_path)
            return sarvam_job_id, verified_duration
        except ApiError as exc:
            status = getattr(exc, "status_code", None)
            if status in (401, 403):
                raise ProviderAuthError("Sarvam Batch STT authentication failed. Check SARVAM_API_KEY.") from exc
            if status == 429:
                raise ProviderRateLimitError("Sarvam Batch STT rate limit exceeded. Please retry shortly.") from exc
            raise ProviderResponseError(
                f"Sarvam Batch STT returned HTTP {status or 'error'}."
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Sarvam Batch STT submission timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderResponseError("Network error while submitting Sarvam Batch STT job.") from exc
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass

    async def poll_job_once(
        self,
        sarvam_job_id: str,
        language_preference: str = "auto",
        duration_seconds: Optional[float] = None,
    ) -> tuple[str, Optional[SpeechTranscriptionResponse], Optional[str]]:
        if not self.api_key:
            raise ProviderNotConfiguredError("SARVAM_API_KEY is not configured.")

        sarvam_lang = LANGUAGE_CODE_MAP.get(language_preference, "unknown")

        def _check_and_download() -> tuple[str, Optional[dict[str, Any]], Optional[str]]:
            client = SarvamAI(
                api_subscription_key=self.api_key,
                timeout=self.timeout_seconds,
            )
            job = SpeechToTextJob(job_id=sarvam_job_id, client=client.speech_to_text_job)
            status_resp = job.get_status()
            state = (getattr(status_resp, "job_state", "") or "").strip().lower()

            if state == "failed":
                err_msg = getattr(status_resp, "error_message", None) or "Sarvam Batch STT job failed."
                return "failed", None, err_msg

            if state != "completed":
                return "processing", None, None

            with tempfile.TemporaryDirectory(prefix="nf_batch_out_") as out_dir:
                ok = job.download_outputs(output_dir=out_dir)
                if not ok:
                    raise ProviderResponseError("Sarvam Batch STT failed to download outputs.")
                json_files = list(Path(out_dir).glob("*.json"))
                if not json_files:
                    raise ProviderResponseError("Sarvam Batch STT produced no JSON output file.")
                raw_text = json_files[0].read_text(encoding="utf-8")
                return "completed", json.loads(raw_text), None

        try:
            state, payload, err_msg = await asyncio.to_thread(_check_and_download)
        except ApiError as exc:
            status = getattr(exc, "status_code", None)
            if status in (401, 403):
                raise ProviderAuthError("Sarvam Batch STT authentication failed.") from exc
            if status == 429:
                raise ProviderRateLimitError("Sarvam Batch STT rate limit exceeded.") from exc
            raise ProviderResponseError(f"Sarvam Batch STT status error (HTTP {status}).") from exc
        except ValueError as exc:
            raise ProviderResponseError("Sarvam Batch STT returned malformed JSON output.") from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Sarvam Batch STT polling timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderResponseError("Network error while polling Sarvam Batch STT job.") from exc

        if state == "failed":
            return "failed", None, err_msg
        if state != "completed" or payload is None:
            return "processing", None, None

        parsed = self.parse_diarized_output(
            payload=payload,
            default_language=sarvam_lang,
            duration_seconds=duration_seconds,
            job_id=sarvam_job_id,
        )
        return "completed", parsed, None

    async def transcribe(
        self,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
        language_preference: str = "auto",
        duration_seconds: Optional[float] = None,
    ) -> SpeechTranscriptionResponse:
        """Synchronous-style wrapper on SpeechToTextProvider interface that submits and polls to completion."""
        sarvam_job_id, verified_duration = await self.submit_job(
            audio_bytes=audio_bytes,
            filename=filename,
            content_type=content_type,
            language_preference=language_preference,
            duration_seconds=duration_seconds,
        )
        deadline = time.monotonic() + settings.BATCH_JOB_POLL_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            state, result, err_msg = await self.poll_job_once(
                sarvam_job_id=sarvam_job_id,
                language_preference=language_preference,
                duration_seconds=verified_duration,
            )
            if state == "completed" and result is not None:
                return result
            if state == "failed":
                raise ProviderResponseError(err_msg or "Sarvam Batch STT job failed.")
            await asyncio.sleep(self.poll_interval_seconds)

        raise ProviderTimeoutError(
            f"Sarvam Batch STT job '{sarvam_job_id}' timed out after {settings.BATCH_JOB_POLL_TIMEOUT_SECONDS}s."
        )
