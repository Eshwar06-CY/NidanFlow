import { AlertTriangle, CheckCircle2, Clock, XCircle } from 'lucide-react';
import { VERIFICATION_STATUS } from '../utils/clinicalVerification';

export function ConfidenceIndicator({ verificationState, unresolvedIssues, noiseWarning }) {
  // If structured verificationState is not passed, derive from legacy props
  const state = verificationState || {
    status:
      (unresolvedIssues || []).length > 0 || noiseWarning
        ? VERIFICATION_STATUS.NEEDS_REVIEW
        : VERIFICATION_STATUS.VERIFIED,
    badge: (unresolvedIssues || []).some((i) => i.toLowerCase().includes('missing'))
      ? 'MISSING'
      : (unresolvedIssues || []).length > 0 || noiseWarning
        ? 'NEEDS_REVIEW'
        : 'VERIFIED',
    title:
      (unresolvedIssues || []).length > 0
        ? 'Clarification Required Before Approval'
        : noiseWarning
          ? 'Background Noise Advisory'
          : 'All Critical Fields Verified',
    description: noiseWarning || 'No incomplete medication durations or critical ambiguities detected.',
    issues: unresolvedIssues || [],
    canApprove: (unresolvedIssues || []).length === 0 && !noiseWarning,
  };

  // State 1: EXTRACTION_FAILED
  if (state.status === VERIFICATION_STATUS.EXTRACTION_FAILED) {
    return (
      <div
        role="alert"
        className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-900"
      >
        <XCircle className="mt-0.5 h-4.5 w-4.5 shrink-0 text-rose-600" aria-hidden="true" />
        <div className="flex-1 space-y-1">
          <div className="flex items-center justify-between gap-2">
            <p className="font-semibold">{state.title || 'Clinical Extraction Failed'}</p>
            <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-800">
              {state.badge || 'FAILED'}
            </span>
          </div>
          <p className="text-xs text-rose-800">
            {state.description || 'Gemini clinical extraction request failed or timed out.'}
          </p>
          {state.issues && state.issues.length > 0 && (
            <ul className="list-disc space-y-0.5 pl-4 text-xs text-rose-800">
              {state.issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
    );
  }

  // State 2: NOT_ASSESSED
  if (state.status === VERIFICATION_STATUS.NOT_ASSESSED) {
    return (
      <div className="flex items-start gap-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-sm text-slate-800">
        <Clock className="mt-0.5 h-4.5 w-4.5 shrink-0 text-slate-500" aria-hidden="true" />
        <div className="flex-1 space-y-1">
          <div className="flex items-center justify-between gap-2">
            <p className="font-semibold">{state.title || 'Clinical Assessment Pending'}</p>
            <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
              {state.badge || 'NOT ASSESSED'}
            </span>
          </div>
          <p className="text-xs text-slate-600">
            {state.description || 'Consultation audio has not been clinically extracted yet.'}
          </p>
        </div>
      </div>
    );
  }

  // State 3: VERIFIED
  if (state.status === VERIFICATION_STATUS.VERIFIED) {
    return (
      <div className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm text-emerald-800">
        <CheckCircle2 className="mt-0.5 h-4.5 w-4.5 shrink-0 text-emerald-600" aria-hidden="true" />
        <div className="flex-1">
          <div className="flex items-center justify-between gap-2">
            <p className="font-semibold">{state.title || 'All Critical Fields Verified'}</p>
            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
              {state.badge || 'VERIFIED'}
            </span>
          </div>
          <p className="text-xs text-emerald-700">
            {state.description || 'No incomplete medication durations or critical ambiguities detected.'}
          </p>
        </div>
      </div>
    );
  }

  // State 4: NEEDS_REVIEW (default if issues or warnings present)
  const isMissing = (state.badge || '').toUpperCase() === 'MISSING';
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-[#D97706]"
    >
      {isMissing ? (
        <XCircle className="mt-0.5 h-4.5 w-4.5 shrink-0 text-red-600" aria-hidden="true" />
      ) : (
        <AlertTriangle className="mt-0.5 h-4.5 w-4.5 shrink-0" aria-hidden="true" />
      )}
      <div className="flex-1 space-y-1">
        <div className="flex items-center justify-between gap-2">
          <p className="font-semibold">
            {state.title || 'Clarification Required Before Approval'}
          </p>
          <span
            className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
              isMissing ? 'bg-red-100 text-red-700' : 'bg-amber-100 text-[#D97706]'
            }`}
          >
            {state.badge || 'NEEDS_REVIEW'}
          </span>
        </div>
        {state.description && <p className="text-xs text-amber-800">{state.description}</p>}
        {state.issues && state.issues.length > 0 && (
          <ul className="list-disc space-y-0.5 pl-4 text-xs text-amber-900">
            {state.issues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
