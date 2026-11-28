import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from schemas.speech import SpeechTranscriptionResponse


@dataclass
class TranscriptionJobRecord:
    job_id: str
    consultation_id: str
    routing_mode: str  # "sync" | "batch"
    provider: str
    status: str  # "processing" | "completed" | "failed"
    duration_seconds: float
    language_preference: str
    created_at: str
    sarvam_job_id: Optional[str] = None
    result: Optional[SpeechTranscriptionResponse] = None
    error_message: Optional[str] = None


class TranscriptionJobStore:
    """In-memory job registry (lost on backend restart; bound to consultation_id)."""

    def __init__(self) -> None:
        self._jobs: dict[str, TranscriptionJobRecord] = {}

    def create_job(
        self,
        consultation_id: str,
        routing_mode: str,
        provider: str,
        status: str,
        duration_seconds: float,
        language_preference: str,
        sarvam_job_id: Optional[str] = None,
        result: Optional[SpeechTranscriptionResponse] = None,
    ) -> TranscriptionJobRecord:
        job_id = f"stt-{uuid.uuid4().hex[:12]}"
        record = TranscriptionJobRecord(
            job_id=job_id,
            consultation_id=consultation_id,
            routing_mode=routing_mode,
            provider=provider,
            status=status,
            duration_seconds=round(duration_seconds, 2),
            language_preference=language_preference,
            created_at=datetime.now(timezone.utc).isoformat(),
            sarvam_job_id=sarvam_job_id,
            result=result,
        )
        self._jobs[job_id] = record
        return record

    def get_job(self, job_id: str) -> Optional[TranscriptionJobRecord]:
        return self._jobs.get(job_id)

    def clear(self) -> None:
        self._jobs.clear()


job_store = TranscriptionJobStore()
