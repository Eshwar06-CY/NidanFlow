import { AlertTriangle, CheckCircle2, XCircle } from 'lucide-react';

export function ConfidenceIndicator({ unresolvedIssues, noiseWarning }) {
  const hasMissing = unresolvedIssues.some((issue) => issue.toLowerCase().includes('missing'));
  const hasIssues = unresolvedIssues.length > 0;
  const statusLabel = hasMissing ? 'MISSING' : hasIssues || noiseWarning ? 'NEEDS_REVIEW' : 'VERIFIED';

  if (statusLabel === 'VERIFIED') {
    return (
      <div className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm text-emerald-800">
        <CheckCircle2 className="mt-0.5 h-4.5 w-4.5 shrink-0 text-emerald-600" aria-hidden="true" />
        <div className="flex-1">
          <div className="flex items-center justify-between gap-2">
            <p className="font-semibold">All Critical Fields Verified</p>
            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
              VERIFIED
            </span>
          </div>
          <p className="text-xs text-emerald-700">
            No incomplete medication durations or critical ambiguities detected.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-[#D97706]"
    >
      {hasMissing ? (
        <XCircle className="mt-0.5 h-4.5 w-4.5 shrink-0 text-red-600" aria-hidden="true" />
      ) : (
        <AlertTriangle className="mt-0.5 h-4.5 w-4.5 shrink-0" aria-hidden="true" />
      )}
      <div className="flex-1 space-y-1">
        <div className="flex items-center justify-between gap-2">
          <p className="font-semibold">
            {hasIssues ? 'Clarification Required Before Approval' : 'Background Noise Advisory'}
          </p>
          <span
            className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
              hasMissing ? 'bg-red-100 text-red-700' : 'bg-amber-100 text-[#D97706]'
            }`}
          >
            {statusLabel}
          </span>
        </div>
        {noiseWarning && <p className="text-xs text-amber-800">{noiseWarning}</p>}
        {hasIssues && (
          <ul className="list-disc space-y-0.5 pl-4 text-xs text-amber-900">
            {unresolvedIssues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
