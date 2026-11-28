import { CheckCircle2, Clock, FileText, Mic, Sparkles, Stethoscope } from 'lucide-react';
import { LanguageSelector } from './LanguageSelector';
import { DemoScenarioCard } from './DemoScenarioCard';
import { getLanguageLabel } from '../data/languages';

export function ConsultationDashboard({
  selectedLanguage,
  onSelectLanguage,
  onStartLiveConsultation,
  demoScenarios,
  onLaunchDemo,
  recentConsultations,
  activeConsultation,
  onResumeActive,
}) {
  return (
    <div className="space-y-6">
      {activeConsultation && (
        <div className="flex flex-col justify-between gap-3 rounded-2xl border border-teal-200 bg-teal-50/70 p-4 sm:flex-row sm:items-center">
          <div className="flex items-center gap-3">
            <Stethoscope className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-slate-900">
                Active consultation in progress: {activeConsultation.title}
              </p>
              <p className="text-xs text-slate-600">
                Your clinical note and summary edits are preserved.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onResumeActive}
            className="inline-flex cursor-pointer items-center justify-center rounded-xl bg-[#0F766E] px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-800"
          >
            Resume Consultation
          </button>
        </div>
      )}

      {/* Doctor Workspace & Primary Action */}
      <section
        aria-labelledby="workspace-heading"
        className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8"
      >
        <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-xl space-y-2">
            <div className="inline-flex items-center gap-1.5 rounded-md bg-teal-50 px-2.5 py-1 text-xs font-medium text-[#0F766E]">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Doctor Workspace</span>
            </div>
            <h2
              id="workspace-heading"
              className="text-2xl font-semibold tracking-tight text-slate-900"
            >
              Start Ambient Consultation
            </h2>
            <p className="text-sm leading-relaxed text-slate-600">
              Capture a live consultation using your microphone or run a simulated vernacular
              scenario below to review structured SOAP notes and patient summaries.
            </p>
          </div>

          <div className="shrink-0">
            <button
              type="button"
              onClick={onStartLiveConsultation}
              className="inline-flex w-full cursor-pointer items-center justify-center gap-2.5 rounded-xl bg-[#0F766E] px-7 py-4 text-base font-semibold text-white shadow-xs transition hover:bg-teal-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0F766E] sm:w-auto"
            >
              <Mic className="h-5 w-5" aria-hidden="true" />
              <span>Start Consultation</span>
            </button>
          </div>
        </div>

        <div className="mt-8 border-t border-slate-100 pt-6">
          <LanguageSelector
            selectedLanguage={selectedLanguage}
            onSelectLanguage={onSelectLanguage}
          />
        </div>
      </section>

      {/* Demo Consultations */}
      <section aria-labelledby="demos-heading" className="space-y-3">
        <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
          <h2 id="demos-heading" className="text-lg font-semibold text-slate-900">
            Demo Consultations
          </h2>
          <p className="text-xs text-slate-500">
            Simulated clinical scenarios — not real diagnoses or medical advice
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {demoScenarios.map((scenario) => (
            <DemoScenarioCard
              key={scenario.id}
              scenario={scenario}
              onLaunch={onLaunchDemo}
            />
          ))}
        </div>
      </section>

      {/* Recent Consultation Summary */}
      <section
        aria-labelledby="recent-heading"
        className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
      >
        <div className="flex items-center justify-between border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2">
            <FileText className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
            <h2 id="recent-heading" className="text-lg font-semibold text-slate-900">
              Recent Consultation Summary
            </h2>
          </div>
          <span className="text-xs font-medium text-slate-500">
            {recentConsultations.length} {recentConsultations.length === 1 ? 'session' : 'sessions'}
          </span>
        </div>

        {recentConsultations.length === 0 ? (
          <div className="py-6 text-center text-sm text-slate-500">
            No completed consultations in this session yet. Start a consultation or run a demo above.
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {recentConsultations.map((item) => (
              <div
                key={item.completedAt}
                className="flex flex-col gap-2 py-4 first:pt-4 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-slate-900">{item.title}</span>
                    <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
                      <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                      Approved
                    </span>
                    <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                      {getLanguageLabel(item.language)}
                    </span>
                  </div>
                  <p className="text-sm text-slate-600">
                    {item.chiefComplaint || 'No chief complaint recorded'} —{' '}
                    <span className="text-slate-500">{item.assessment || 'Reviewed'}</span>
                  </p>
                </div>

                <div className="flex items-center gap-1.5 text-xs text-slate-500">
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{item.completedTimeLabel}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
