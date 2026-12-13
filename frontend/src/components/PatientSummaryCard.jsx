import { Globe, UserCheck } from 'lucide-react';
import { ConfidenceIndicator } from './ConfidenceIndicator';
import { ApprovalPanel } from './ApprovalPanel';
import { getLanguageLabel } from '../data/languages';

export function PatientSummaryCard({
  patientSummary,
  onUpdateSummary,
  verificationState,
  unresolvedIssues = [],
  noiseWarning,
  isApproved,
  onApprove,
}) {
  const canApprove = verificationState
    ? verificationState.canApprove
    : unresolvedIssues.length === 0;

  return (
    <section
      aria-labelledby="patient-summary-heading"
      className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
    >
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal-50 text-[#0F766E]">
              <UserCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h2 id="patient-summary-heading" className="text-lg font-semibold text-slate-900">
                Patient Summary
              </h2>
              <p className="text-xs text-slate-500">
                Friendly explanation for patient playback &amp; sharing
              </p>
            </div>
          </div>

          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700">
            <Globe className="h-3.5 w-3.5 text-[#0F766E]" aria-hidden="true" />
            {getLanguageLabel(patientSummary.language)}
          </span>
        </div>

        <ConfidenceIndicator
          verificationState={verificationState}
          unresolvedIssues={unresolvedIssues}
          noiseWarning={noiseWarning}
        />

        <div>
          <label
            htmlFor="patient-localized-summary"
            className="block text-xs font-semibold uppercase tracking-wider text-slate-500"
          >
            Patient Explanation ({getLanguageLabel(patientSummary.language)})
          </label>
          <textarea
            id="patient-localized-summary"
            rows={4}
            value={patientSummary.localizedText}
            placeholder={`Enter patient-friendly explanation in ${getLanguageLabel(patientSummary.language)}...`}
            onChange={(e) =>
              onUpdateSummary({ ...patientSummary, localizedText: e.target.value })
            }
            className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-sm leading-relaxed text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
          />
        </div>

        <div>
          <label
            htmlFor="patient-english-summary"
            className="block text-xs font-semibold uppercase tracking-wider text-slate-500"
          >
            English Reference / Subtitle
          </label>
          <textarea
            id="patient-english-summary"
            rows={3}
            value={patientSummary.englishText}
            placeholder="Enter English reference summary..."
            onChange={(e) =>
              onUpdateSummary({ ...patientSummary, englishText: e.target.value })
            }
            className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-sm leading-relaxed text-slate-700 focus:border-[#0F766E] focus:bg-white focus:outline-none"
          />
        </div>
      </div>

      <div className="mt-6">
        <ApprovalPanel
          canApprove={canApprove}
          isApproved={isApproved}
          onApprove={onApprove}
          isAwaitingClinician={verificationState?.isAwaitingClinician ?? false}
        />
      </div>
    </section>
  );
}
