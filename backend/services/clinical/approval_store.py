import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional


@dataclass(frozen=True)
class ApprovalRecord:
    consultation_id: str
    content_hash: str
    approved_at: str


class ConsultationApprovalStore:
    """In-memory server-side approval registry bound to consultation ID and reviewed content hash."""

    def __init__(self) -> None:
        self._records: dict[str, ApprovalRecord] = {}

    @staticmethod
    def compute_content_hash(
        patient_summary: dict,
        prescription: list[dict],
        speaker_mappings: Optional[list[dict]] = None,
    ) -> str:
        canonical_payload = {
            "patient_summary": {
                "language": (patient_summary.get("language") or "").strip(),
                "localized_text": (patient_summary.get("localized_text") or "").strip(),
                "english_text": (patient_summary.get("english_text") or "").strip(),
            },
            "prescription": [
                {
                    "medicine_name": (item.get("medicine_name") or "").strip(),
                    "dosage": (item.get("dosage") or "").strip(),
                    "frequency": (item.get("frequency") or "").strip(),
                    "duration": (item.get("duration") or "").strip(),
                }
                for item in prescription
            ],
            "speaker_mappings": sorted(
                [
                    {
                        "speaker_id": (m.get("speaker_id") or "").strip(),
                        "assigned_role": (m.get("assigned_role") or "UNKNOWN").strip(),
                    }
                    for m in (speaker_mappings or [])
                ],
                key=lambda x: x["speaker_id"],
            ),
        }
        encoded = json.dumps(canonical_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def record_approval(
        self,
        consultation_id: str,
        patient_summary: dict,
        prescription: list[dict],
        speaker_mappings: Optional[list[dict]] = None,
    ) -> ApprovalRecord:
        content_hash = self.compute_content_hash(
            patient_summary, prescription, speaker_mappings=speaker_mappings
        )
        record = ApprovalRecord(
            consultation_id=consultation_id,
            content_hash=content_hash,
            approved_at=datetime.now(timezone.utc).isoformat(),
        )
        self._records[consultation_id] = record
        return record

    def verify_approval(
        self,
        consultation_id: str,
        patient_summary: dict,
        prescription: list[dict],
        speaker_mappings: Optional[list[dict]] = None,
    ) -> tuple[bool, Optional[str]]:
        record = self._records.get(consultation_id)
        if not record:
            return False, "Consultation has not been approved on the server."

        current_hash = self.compute_content_hash(
            patient_summary, prescription, speaker_mappings=speaker_mappings
        )
        if current_hash != record.content_hash:
            return (
                False,
                "Approval invalidated: reviewed clinical summary, prescription, or speaker-role mapping was modified after approval.",
            )

        return True, None

    def invalidate(self, consultation_id: str) -> None:
        self._records.pop(consultation_id.strip(), None)

    def clear(self) -> None:
        self._records.clear()


approval_store = ConsultationApprovalStore()
