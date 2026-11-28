from typing import Optional
from pydantic import BaseModel, Field, field_validator, model_validator


class TranscriptSegment(BaseModel):
    """Normalized diarized and timestamped transcript segment."""

    segment_id: str = Field(..., min_length=1)
    speaker_id: Optional[str] = Field(
        None,
        description="Neutral speaker label (e.g., 'Speaker 00'); None if not provided by STT.",
    )
    start_time: Optional[float] = Field(None, ge=0.0)
    end_time: Optional[float] = Field(None, ge=0.0)
    text: str = Field(..., min_length=1)

    @field_validator("text")
    @classmethod
    def text_must_not_be_blank(cls, value: str) -> str:
        stripped = (value or "").strip()
        if not stripped:
            raise ValueError("Transcript segment text must not be empty.")
        return stripped

    @field_validator("speaker_id")
    @classmethod
    def normalize_speaker_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("speaker_id cannot be blank whitespace; use None if unavailable.")
        return stripped

    @model_validator(mode="after")
    def validate_timestamps(self) -> "TranscriptSegment":
        if self.start_time is not None and self.end_time is not None:
            if self.end_time < self.start_time:
                raise ValueError("end_time must be greater than or equal to start_time.")
        return self


class SpeechTranscriptionResponse(BaseModel):
    """Structured speech-to-text response for both REST and Batch providers."""

    transcript: str = Field(..., description="Full transcribed text")
    detected_language: str = Field(..., description="BCP-47 or language code detected by STT")
    provider: str = Field(..., description="STT provider identifier")
    processing_mode: str = Field(..., description="'live' or 'demo'")
    processing_status: str = Field(..., description="Processing outcome status")
    duration_seconds: Optional[float] = Field(None, description="Verified clip duration in seconds")
    job_id: Optional[str] = Field(None, description="Batch job identifier when processed asynchronously")
    segments: list[TranscriptSegment] = Field(default_factory=list)
    diarization_available: bool = False
    timestamps_available: bool = False
    limitation_note: Optional[str] = None


class TranscriptionJobSubmitResponse(BaseModel):
    """Response returned when submitting a consultation recording for transcription."""

    job_id: str
    consultation_id: str
    status: str
    routing_mode: str = Field(..., description="'sync' (<=30s) or 'batch' (>30s)")
    provider: str
    duration_seconds: float
    result: Optional[SpeechTranscriptionResponse] = None


class TranscriptionJobStatusResponse(BaseModel):
    """Response returned when polling a transcription job."""

    job_id: str
    consultation_id: str
    status: str
    routing_mode: str
    provider: str
    error_message: Optional[str] = None
    result: Optional[SpeechTranscriptionResponse] = None
