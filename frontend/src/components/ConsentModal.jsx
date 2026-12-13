import { useEffect, useState } from 'react';
import { ShieldAlert, ShieldCheck, UserCheck, X } from 'lucide-react';

export const CONSENT_VERSION = '1.0.0';

export function ConsentModal({
  isOpen,
  isSubmitting,
  errorMessage,
  onAccept,
  onDecline,
  onCancel,
}) {
  const [caregiverConsent, setCaregiverConsent] = useState(false);

  // Always reset optional caregiver-sharing consent to unchecked when opened/closed
  useEffect(() => {
    setCaregiverConsent(false);
  }, [isOpen]);

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="consent-modal-title"
    >
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-teal-50 text-[#0F766E]">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h2 id="consent-modal-title" className="text-lg font-semibold text-slate-900">
                Patient Consultation Consent
              </h2>
              <p className="text-xs text-slate-500">
                Consent Version {CONSENT_VERSION} — Required before microphone capture
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={isSubmitting}
            onClick={onCancel}
            aria-label="Close consent dialog without consenting"
            className="cursor-pointer rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4.5 w-4.5" aria-hidden="true" />
          </button>
        </div>

        <div className="mt-4 space-y-3 text-sm text-slate-700">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-2 text-xs leading-relaxed text-slate-600">
            <p>
              <strong className="text-slate-800">What is recorded:</strong> Consultation audio
              (up to 10 minutes) and spoken consultation text during this visit.
            </p>
            <p>
              <strong className="text-slate-800">Why &amp; how it is processed:</strong> Audio is
              transcribed to prepare a clinician-reviewed SOAP note and regional-language patient
              summary (using Sarvam AI &amp; Gemini in Live Mode, or browser speech recognition
              fallback).
            </p>
            <p>
              <strong className="text-slate-800">Retention policy:</strong> Raw consultation
              recordings are processed temporarily for transcription and are not permanently
              stored. Generated, clinician-approved patient-facing audio summaries may be retained
              in private, restricted server storage for authenticated patient playback.
            </p>
          </div>

          <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-200 bg-white p-3.5 text-xs text-slate-700 hover:bg-slate-50">
            <input
              type="checkbox"
              checked={caregiverConsent}
              disabled={isSubmitting}
              onChange={(e) => setCaregiverConsent(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-[#0F766E] focus:ring-[#0F766E]"
            />
            <span>
              <strong className="inline-flex items-center gap-1 text-slate-900">
                <UserCheck className="h-3.5 w-3.5 text-[#0F766E]" aria-hidden="true" />
                Optional Caregiver-Sharing Consent:
              </strong>{' '}
              Patient also consents to sharing the approved care summary with a designated
              caregiver via WhatsApp. (Recording consent alone does not authorize caregiver
              sharing.)
            </span>
          </label>

          {errorMessage && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-[#D97706]"
            >
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{errorMessage}</span>
            </div>
          )}
        </div>

        <div className="mt-6 flex flex-col-reverse gap-2.5 border-t border-slate-100 pt-4 sm:flex-row sm:justify-end">
          <button
            type="button"
            disabled={isSubmitting}
            onClick={onDecline}
            className="cursor-pointer rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
          >
            Decline Recording
          </button>

          <button
            type="button"
            disabled={isSubmitting}
            onClick={() => onAccept({ caregiverSharingAccepted: caregiverConsent })}
            className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#0F766E] px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-teal-800 disabled:opacity-70"
          >
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            <span>{isSubmitting ? 'Recording Consent...' : 'Accept & Start Recording'}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
