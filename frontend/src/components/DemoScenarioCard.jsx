import { AlertTriangle, Play } from 'lucide-react';

export function DemoScenarioCard({ scenario, onLaunch }) {
  const hasNoiseWarning = Boolean(scenario.noiseWarning);

  return (
    <div className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-xs transition hover:border-slate-300">
      <div>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-slate-900">{scenario.title}</h3>
          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
              hasNoiseWarning
                ? 'border-amber-200 bg-amber-50 text-[#D97706]'
                : 'border-teal-200 bg-teal-50 text-[#0F766E]'
            }`}
          >
            {hasNoiseWarning && <AlertTriangle className="h-3 w-3" aria-hidden="true" />}
            {scenario.badge}
          </span>
        </div>

        <p className="mt-2 text-sm leading-relaxed text-slate-600">
          {scenario.shortDescription}
        </p>

        <div className="mt-3 flex flex-wrap gap-1.5">
          {scenario.detectedPills.map((pill) => (
            <span
              key={pill.label}
              className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-600"
            >
              {pill.label}: <strong className="font-medium text-slate-800">{pill.value}</strong>
            </span>
          ))}
        </div>
      </div>

      <button
        type="button"
        onClick={() => onLaunch(scenario)}
        className="mt-5 inline-flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm font-semibold text-slate-800 transition hover:border-[#0F766E] hover:bg-teal-50 hover:text-[#0F766E]"
      >
        <Play className="h-4 w-4" aria-hidden="true" />
        <span>Run {scenario.title}</span>
      </button>
    </div>
  );
}
