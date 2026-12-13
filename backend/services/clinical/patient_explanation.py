"""Approved-record Multilingual Patient Understanding service (NF-INNOVATION-02).

Transforms ONLY doctor-approved clinical record snapshots into clear, patient-friendly
explanations in Kannada (kn), Hindi (hi), or English (en).
- Never diagnoses independently.
- Never modifies or invents medications, dosages, frequencies, durations, or instructions.
- Preserves uncertainty flags explicitly.
- External Gemini calls run asynchronously off the event loop and outside DB transactions.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from typing import Any, Optional

from config import settings

SUPPORTED_EXPLANATION_LANGUAGES = {
    "kn": "Kannada",
    "hi": "Hindi",
    "en": "English",
}


@dataclass(frozen=True)
class PatientExplanationResult:
    language: str
    explanation_text: str
    english_reference: str
    provider: str
    fallback_used: bool
    safety_note: str


def _format_deterministic_approved_explanation(
    snapshot: dict[str, Any],
    language: str,
) -> tuple[str, str]:
    """Build a strictly grounded explanation from already-approved record fields only."""
    existing_summary = snapshot.get("patient_summary") or {}
    localized_existing = (existing_summary.get("localized_text") or "").strip()
    english_existing = (existing_summary.get("english_text") or "").strip()
    existing_lang = (existing_summary.get("language") or "").strip().lower()[:2]

    lines_en: list[str] = []
    if snapshot.get("chief_complaint"):
        lines_en.append(f"Reason for visit: {snapshot['chief_complaint']}.")
    if snapshot.get("clinical_assessment"):
        lines_en.append(f"Doctor's assessment: {snapshot['clinical_assessment']}.")
    prescriptions = snapshot.get("prescriptions") or []
    if prescriptions:
        med_parts = []
        for rx in prescriptions:
            parts = [
                p.strip()
                for p in (
                    rx.get("medicine_name") or "",
                    rx.get("dosage") or "",
                    rx.get("frequency") or "",
                    rx.get("duration") or "",
                )
                if p and p.strip()
            ]
            desc = " ".join(parts) if parts else "Medication (verify details with doctor)"
            if rx.get("uncertain"):
                desc += " [Please confirm details with your doctor]"
            med_parts.append(desc)
        lines_en.append("Prescribed medicines: " + "; ".join(med_parts) + ".")
    elif snapshot.get("prescription_intent") == "NO_MEDICATION_PRESCRIBED":
        lines_en.append("No new medicines were prescribed during this visit.")
    if snapshot.get("follow_up"):
        lines_en.append(f"Follow-up: {snapshot['follow_up']}.")
    if snapshot.get("lifestyle_advice"):
        lines_en.append(f"Doctor's advice: {snapshot['lifestyle_advice']}.")

    english_text = english_existing or " ".join(lines_en).strip()
    if language == "en":
        return english_text, english_text
    if existing_lang == language and localized_existing:
        return localized_existing, english_text
    # Never silently pretend English text is Kannada/Hindi translation; return grounded text explicitly.
    return localized_existing if existing_lang == language and localized_existing else english_text, english_text


class PatientExplanationService:
    """Generates patient-friendly explanations strictly from approved clinical records."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = (api_key if api_key is not None else settings.GEMINI_API_KEY).strip()
        self.model = model or settings.GEMINI_MODEL

    async def generate(
        self,
        *,
        approved_snapshot: dict[str, Any],
        language: str,
    ) -> PatientExplanationResult:
        lang = (language or "").strip().lower()[:2]
        if lang not in SUPPORTED_EXPLANATION_LANGUAGES:
            raise ValueError(f"Unsupported language '{language}'. Supported: kn, hi, en.")

        if not self.api_key:
            loc_text, eng_text = _format_deterministic_approved_explanation(approved_snapshot, lang)
            return PatientExplanationResult(
                language=lang,
                explanation_text=loc_text,
                english_reference=eng_text,
                provider="deterministic-approved-record",
                fallback_used=True,
                safety_note=(
                    "Generated strictly from approved clinical fields without AI translation "
                    "(GEMINI_API_KEY not configured)."
                ),
            )

        lang_name = SUPPORTED_EXPLANATION_LANGUAGES[lang]
        prompt = (
            "You are a clinical communication assistant. Transform ONLY the approved clinical record "
            f"JSON below into a warm, clear, simple patient explanation in {lang_name} ({lang}) "
            "plus an accurate English reference.\n"
            "STRICT SAFETY RULES:\n"
            "- Never diagnose or add new medical facts.\n"
            "- Never modify, omit, or invent any medicine name, dosage, frequency, or duration.\n"
            "- Never invent lifestyle advice, diet advice, or follow-up dates not present in the record.\n"
            "- Preserve uncertainty markers if any item is marked uncertain=true.\n"
            "Return STRICT JSON with keys: {\"explanation_text\": \"...\", \"english_reference\": \"...\"}.\n\n"
            f"APPROVED_RECORD:\n{json.dumps(approved_snapshot, ensure_ascii=False)}"
        )

        def _call_gemini() -> str:
            from google import genai  # type: ignore

            client = genai.Client(api_key=self.api_key)
            resp = client.models.generate_content(model=self.model, contents=prompt)
            return (getattr(resp, "text", None) or "").strip()

        try:
            raw_text = await asyncio.to_thread(_call_gemini)
            cleaned = raw_text.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`")
                if cleaned.lower().startswith("json"):
                    cleaned = cleaned[4:].strip()
            parsed = json.loads(cleaned)
            exp_text = str(parsed.get("explanation_text") or "").strip()
            eng_ref = str(parsed.get("english_reference") or "").strip()
            if not exp_text or not eng_ref:
                raise ValueError("Empty explanation from Gemini.")
            return PatientExplanationResult(
                language=lang,
                explanation_text=exp_text,
                english_reference=eng_ref,
                provider=f"gemini:{self.model}",
                fallback_used=False,
                safety_note="Simplified strictly from the doctor-approved clinical record.",
            )
        except Exception:
            loc_text, eng_text = _format_deterministic_approved_explanation(approved_snapshot, lang)
            return PatientExplanationResult(
                language=lang,
                explanation_text=loc_text,
                english_reference=eng_text,
                provider="deterministic-approved-record-fallback",
                fallback_used=True,
                safety_note=(
                    "AI simplification unavailable; showing text derived strictly from the "
                    "approved clinical record."
                ),
            )
