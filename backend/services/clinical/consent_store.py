import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

CONSENT_VERSION = "1.0.0"


@dataclass(frozen=True)
class ConsentRecord:
    consultation_id: str
    recording_consented: bool
    caregiver_sharing_consented: bool
    consent_version: str
    recorded_at: str
    consent_token: str


class ConsultationConsentStore:
    """In-memory server-side consent registry bound to consultation ID and cryptographic token."""

    def __init__(self) -> None:
        self._records: dict[str, ConsentRecord] = {}

    def record_consent(
        self,
        consultation_id: str,
        recording_accepted: bool,
        caregiver_sharing_accepted: bool = False,
        consent_version: str = CONSENT_VERSION,
    ) -> ConsentRecord:
        # Caregiver sharing cannot be authorized if recording consent itself was declined
        effective_caregiver = bool(recording_accepted and caregiver_sharing_accepted)
        token = secrets.token_urlsafe(24) if recording_accepted else ""
        record = ConsentRecord(
            consultation_id=consultation_id,
            recording_consented=bool(recording_accepted),
            caregiver_sharing_consented=effective_caregiver,
            consent_version=consent_version or CONSENT_VERSION,
            recorded_at=datetime.now(timezone.utc).isoformat(),
            consent_token=token,
        )
        self._records[consultation_id] = record
        return record

    def verify_recording_consent(
        self,
        consultation_id: Optional[str],
        consent_token: Optional[str],
    ) -> tuple[bool, Optional[str]]:
        if not consultation_id or not consultation_id.strip():
            return False, "Valid consultation_id and patient consent are required before processing."

        record = self._records.get(consultation_id.strip())
        if not record:
            return False, "Patient consent has not been recorded for this consultation."

        if not record.recording_consented:
            return False, "Patient declined recording consent for this consultation."

        if not consent_token or not secrets.compare_digest(record.consent_token, consent_token.strip()):
            return False, "Invalid or mismatched patient consent token for this consultation."

        return True, None

    def get_consent(self, consultation_id: str) -> Optional[ConsentRecord]:
        return self._records.get(consultation_id)

    def clear(self) -> None:
        self._records.clear()


consent_store = ConsultationConsentStore()
