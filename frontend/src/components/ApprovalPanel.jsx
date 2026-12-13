import { useEffect, useState } from 'react';
import { CheckCircle2, Lock } from 'lucide-react';

/**
 * ApprovalPanel — final clinician confirmation gate.
 *
 * Props:
 *   canApprove        {boolean} — Whether all clinical fields pass verification.
 *   isApproved        {boolean} — Whether approval has already been recorded.
 *   onApprove         {Function} — Callback when the approval button is clicked.
 *   isAwaitingClinician {boolean} — True when no doctor speech was detected yet.
 */
export function ApprovalPanel({ canApprove, isApproved, onApprove, isAwaitingClinician = false }) {
  const [confirmedByDoctor, setConfirmedByDoctor] = useState(isApproved);

  useEffect(() => {
    setConfirmedByDoctor(Boolean(isApproved));
  }, [isApproved]);

  const buttonDisabled = !canApprove || !confirmedByDoctor;

  // Contextual blocked message depending on what is preventing approval.
  function blockedLabel() {
    if (isAwaitingClinician) {
      return 'Complete Clinical Assessment to Approve';
    }
    return 'Resolve Issues to Approve';
  }

  return (
    <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
      <label className="flex cursor-pointer items-start gap-2.5 text-sm text-slate-700">
        <input
          type="checkbox"
          checked={confirmedByDoctor}
          disabled={!canApprove}
          onChange={(e) => setConfirmedByDoctor(e.target.checked)}
          className="mt-0.5 h-4 w-4 rounded border-slate-300 text-[#0F766E] focus:ring-[#0F766E] disabled:cursor-not-allowed disabled:opacity-50"
        />
        <span>
          I have reviewed the clinical note, prescription dosages/durations, and patient
          explanation, and approve sharing this summary.
        </span>
      </label>

      <button
        type="button"
        disabled={buttonDisabled}
        onClick={onApprove}
        className={`inline-flex w-full items-center justify-center gap-2 rounded-xl px-5 py-3 text-sm font-semibold transition ${
          buttonDisabled
            ? 'cursor-not-allowed border border-slate-200 bg-slate-200 text-slate-500'
            : 'cursor-pointer bg-[#0F766E] text-white shadow-xs hover:bg-teal-800'
        }`}
      >
        {canApprove ? (
          <>
            <CheckCircle2 className="h-4.5 w-4.5" aria-hidden="true" />
            <span>Approve &amp; Prepare Patient Audio</span>
          </>
        ) : (
          <>
            <Lock className="h-4.5 w-4.5" aria-hidden="true" />
            <span>{blockedLabel()}</span>
          </>
        )}
      </button>
    </div>
  );
}
