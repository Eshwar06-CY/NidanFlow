from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from schemas.speaker import (
    AttributionStatus,
    RoleAttributedSegment,
    SegmentRoleOverride,
    SpeakerMappingEntry,
    SpeakerRole,
)
from services.exceptions import AudioValidationError
from services.speech.diarization import detect_overlapping_segments


@dataclass(frozen=True)
class ConfirmedSpeakerMapping:
    consultation_id: str
    mappings: list[SpeakerMappingEntry]
    role_attributed_segments: list[RoleAttributedSegment]
    confirmed_at: str


class SpeakerMappingStore:
    """In-memory clinician-confirmed speaker-to-role mapping store keyed by consultation ID."""

    def __init__(self) -> None:
        self._records: dict[str, ConfirmedSpeakerMapping] = {}

    @staticmethod
    def validate_mappings(mappings: list[SpeakerMappingEntry]) -> dict[str, SpeakerRole]:
        role_map: dict[str, SpeakerRole] = {}
        doctor_count = 0
        patient_count = 0

        for entry in mappings:
            spk = entry.speaker_id.strip()
            if not spk:
                raise AudioValidationError("Speaker ID in mapping cannot be empty.")
            if spk in role_map:
                raise AudioValidationError(f"Duplicate mapping entry for speaker '{spk}'.")
            if entry.assigned_role == SpeakerRole.DOCTOR:
                doctor_count += 1
                if doctor_count > 1:
                    raise AudioValidationError(
                        "Only one speaker may be assigned the DOCTOR role per consultation."
                    )
            elif entry.assigned_role == SpeakerRole.PATIENT:
                patient_count += 1
                if patient_count > 1:
                    raise AudioValidationError(
                        "Only one speaker may be assigned the primary PATIENT role per consultation."
                    )
            role_map[spk] = entry.assigned_role

        return role_map

    @staticmethod
    def derive_role_attributed_segments(
        segments: list[dict],
        role_map: dict[str, SpeakerRole],
        segment_overrides: Optional[list[SegmentRoleOverride]] = None,
    ) -> list[RoleAttributedSegment]:
        override_map: dict[str, SpeakerRole] = {}
        for ov in segment_overrides or []:
            sid = ov.segment_id.strip()
            if not sid:
                raise AudioValidationError("Segment ID in override cannot be empty.")
            if sid in override_map:
                raise AudioValidationError(f"Duplicate role override for segment '{sid}'.")
            override_map[sid] = ov.assigned_role

        overlap_map = detect_overlapping_segments(segments)
        derived: list[RoleAttributedSegment] = []
        seen_ids: set[str] = set()
        for idx, seg in enumerate(segments):
            seg_id = str(seg.get("segment_id") or f"seg-{idx + 1:03d}")
            seen_ids.add(seg_id)
            raw_spk = seg.get("speaker_id")
            speaker_id = str(raw_spk).strip() if raw_spk is not None and str(raw_spk).strip() else None
            text = str(seg.get("text") or "").strip()
            if not text:
                continue

            overlap_ids = overlap_map.get(seg_id, [])
            base_role = (
                role_map.get(speaker_id, SpeakerRole.UNKNOWN)
                if speaker_id is not None
                else SpeakerRole.UNKNOWN
            )
            raw_conf = seg.get("attribution_confidence")
            conf_val = float(raw_conf) if isinstance(raw_conf, (int, float)) and 0.0 <= float(raw_conf) <= 1.0 else None

            if seg_id in override_map:
                assigned_role = override_map[seg_id]
                status = (
                    AttributionStatus.UNASSIGNED
                    if assigned_role == SpeakerRole.UNKNOWN
                    else AttributionStatus.CONFIRMED
                )
                source = "DOCTOR_OVERRIDE"
                corr_status = "CORRECTED"
                orig_role = base_role if base_role != assigned_role else base_role
            elif speaker_id is None:
                assigned_role = SpeakerRole.UNKNOWN
                status = AttributionStatus.UNAVAILABLE
                source = "UNAVAILABLE"
                corr_status = "AMBIGUOUS"
                orig_role = None
            else:
                assigned_role = base_role
                status = (
                    AttributionStatus.UNASSIGNED
                    if assigned_role == SpeakerRole.UNKNOWN
                    else AttributionStatus.CONFIRMED
                )
                source = str(seg.get("attribution_source") or "CLINICIAN_MAPPING")
                corr_status = "AMBIGUOUS" if (overlap_ids or assigned_role == SpeakerRole.UNKNOWN) else "ORIGINAL"
                orig_role = None

            ambiguous = bool(
                overlap_ids
                or speaker_id is None
                or (speaker_id.upper() == "UNKNOWN")
                or assigned_role == SpeakerRole.UNKNOWN
            )

            derived.append(
                RoleAttributedSegment(
                    segment_id=seg_id,
                    speaker_id=speaker_id,
                    assigned_role=assigned_role,
                    start_time=seg.get("start_time"),
                    end_time=seg.get("end_time"),
                    text=text,
                    attribution_status=status,
                    attribution_confidence=conf_val,
                    attribution_source=source,
                    correction_status=corr_status,
                    original_speaker_id=speaker_id if seg_id in override_map else None,
                    original_role=orig_role,
                    overlapping_speech=bool(overlap_ids),
                    overlap_with_segment_ids=overlap_ids,
                    ambiguous_attribution=ambiguous,
                )
            )

        unknown_overrides = set(override_map.keys()) - seen_ids
        if unknown_overrides:
            raise AudioValidationError(
                f"Segment override references unknown segment_id(s): {', '.join(sorted(unknown_overrides))}."
            )
        return derived

    def save_mapping(
        self,
        consultation_id: str,
        mappings: list[SpeakerMappingEntry],
        segments: list[dict],
        segment_overrides: Optional[list[SegmentRoleOverride]] = None,
    ) -> ConfirmedSpeakerMapping:
        role_map = self.validate_mappings(mappings)
        attributed = self.derive_role_attributed_segments(
            segments, role_map, segment_overrides=segment_overrides
        )
        record = ConfirmedSpeakerMapping(
            consultation_id=consultation_id.strip(),
            mappings=list(mappings),
            role_attributed_segments=attributed,
            confirmed_at=datetime.now(timezone.utc).isoformat(),
        )
        self._records[record.consultation_id] = record
        return record

    def get_mapping(self, consultation_id: str) -> Optional[ConfirmedSpeakerMapping]:
        return self._records.get(consultation_id.strip())

    def clear(self) -> None:
        self._records.clear()


speaker_mapping_store = SpeakerMappingStore()
