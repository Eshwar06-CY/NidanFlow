"""Replaceable speaker diarization provider abstraction and overlap detection (NF-INNOVATION-01).

Never infers clinical roles (DOCTOR, PATIENT, ATTENDANT, CAREGIVER) from speaking order,
voice pitch, or speaking frequency. Unattributed or overlapping speech is explicitly marked
so clinicians can review and confirm attribution safely.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

from pydantic import BaseModel, Field

from schemas.speech import SpeechTranscriptionResponse


class DiarizationSegment(BaseModel):
    """Normalized diarized segment preserving timestamps, confidence, source, and overlap metadata."""

    segment_id: str = Field(..., min_length=1)
    speaker_id: Optional[str] = None
    start_time: Optional[float] = Field(None, ge=0.0)
    end_time: Optional[float] = Field(None, ge=0.0)
    text: str = Field(..., min_length=1)
    attribution_confidence: Optional[float] = Field(None, ge=0.0, le=1.0)
    attribution_source: str = Field(default="PROVIDER_DIARIZATION")
    overlapping_speech: bool = False
    overlap_with_segment_ids: list[str] = Field(default_factory=list)


class DiarizationResult(BaseModel):
    """Structured output returned by any DiarizationProvider implementation."""

    segments: list[DiarizationSegment] = Field(default_factory=list)
    provider: str
    diarization_available: bool = False
    speaker_count: int = 0
    overlap_detected: bool = False
    limitation_note: Optional[str] = None


def detect_overlapping_segments(segments: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Return mapping of segment_id -> list of overlapping segment_ids from different/unknown speakers.

    Uses strict temporal interval overlap: `start_a < end_b and start_b < end_a`.
    Two consecutive segments touching at the boundary (end_a == start_b) are NOT treated as overlap.
    """
    timed: list[tuple[str, Optional[str], float, float]] = []
    for idx, seg in enumerate(segments):
        seg_id = str(seg.get("segment_id") or f"seg-{idx + 1:03d}")
        raw_spk = seg.get("speaker_id")
        speaker_id = str(raw_spk).strip() if raw_spk is not None and str(raw_spk).strip() else None
        start = seg.get("start_time")
        end = seg.get("end_time")
        if (
            isinstance(start, (int, float))
            and isinstance(end, (int, float))
            and end > start
        ):
            timed.append((seg_id, speaker_id, float(start), float(end)))

    overlaps: dict[str, list[str]] = {}
    for i in range(len(timed)):
        id_a, spk_a, start_a, end_a = timed[i]
        for j in range(i + 1, len(timed)):
            id_b, spk_b, start_b, end_b = timed[j]
            if start_a < end_b and start_b < end_a:
                # Overlap between distinct speakers or when either speaker is unknown/missing
                if spk_a is None or spk_b is None or spk_a != spk_b or spk_a.upper() == "UNKNOWN":
                    overlaps.setdefault(id_a, []).append(id_b)
                    overlaps.setdefault(id_b, []).append(id_a)
    return overlaps


class DiarizationProvider(ABC):
    """Replaceable abstraction for speaker diarization backends."""

    @abstractmethod
    def diarize(self, transcription: SpeechTranscriptionResponse) -> DiarizationResult:
        """Transform a transcription response into diarized segments with overlap metadata."""


class SarvamDiarizationAdapter(DiarizationProvider):
    """Adapter preserving Sarvam STT diarization output without guessing clinical roles."""

    def diarize(self, transcription: SpeechTranscriptionResponse) -> DiarizationResult:
        raw_segments = [seg.model_dump() for seg in (transcription.segments or [])]
        overlap_map = detect_overlapping_segments(raw_segments)
        distinct_speakers: set[str] = set()
        result_segments: list[DiarizationSegment] = []

        for idx, seg in enumerate(transcription.segments or []):
            seg_id = str(seg.segment_id or f"seg-{idx + 1:03d}")
            speaker_id = seg.speaker_id.strip() if seg.speaker_id and seg.speaker_id.strip() else None
            if speaker_id and speaker_id.upper() != "UNKNOWN":
                distinct_speakers.add(speaker_id)
            overlap_ids = overlap_map.get(seg_id, [])
            source = (
                "SARVAM_DIARIZATION"
                if transcription.diarization_available and speaker_id
                else "UNAVAILABLE"
            )
            result_segments.append(
                DiarizationSegment(
                    segment_id=seg_id,
                    speaker_id=speaker_id,
                    start_time=seg.start_time,
                    end_time=seg.end_time,
                    text=seg.text,
                    attribution_confidence=None,
                    attribution_source=source,
                    overlapping_speech=bool(overlap_ids),
                    overlap_with_segment_ids=overlap_ids,
                )
            )

        note = transcription.limitation_note
        if not transcription.diarization_available and not note:
            note = (
                "Speaker diarization was unavailable for this audio; "
                "all segments remain UNKNOWN until clinician review."
            )

        return DiarizationResult(
            segments=result_segments,
            provider=transcription.provider,
            diarization_available=transcription.diarization_available,
            speaker_count=len(distinct_speakers),
            overlap_detected=bool(overlap_map),
            limitation_note=note,
        )
