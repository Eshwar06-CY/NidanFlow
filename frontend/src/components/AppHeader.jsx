import { Activity, AlertTriangle, CheckCircle2, Server } from 'lucide-react';

const STATE_BADGES = {
  IDLE: { label: 'Status: Ready', classes: 'border-teal-200 bg-teal-50 text-[#0F766E]', dot: 'bg-[#0F766E]' },
  LISTENING: { label: 'Status: Listening', classes: 'border-amber-200 bg-amber-50 text-[#D97706]', dot: 'bg-[#D97706] animate-pulse' },
  REVIEW: { label: 'Status: Clinical Review', classes: 'border-slate-300 bg-slate-100 text-slate-800', dot: 'bg-slate-600' },
  AUDIO_READY: { label: 'Status: Approved & Audio Ready', classes: 'border-emerald-200 bg-emerald-50 text-emerald-700', dot: 'bg-emerald-600' },
};

export function AppHeader({ consultationState, apiHealth, providerStatus }) {
  const isBackendOnline = apiHealth?.status === 'ok';
  const badge = STATE_BADGES[consultationState] || STATE_BADGES.IDLE;
  const liveReady = Boolean(providerStatus?.live_mode_ready);

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-6xl flex-col gap-3 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#0F766E] text-white shadow-xs">
            <Activity className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">
              NidanFlow
            </h1>
            <p className="text-sm text-slate-500">
              Ambient Vernacular Clinical Scribe
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium sm:text-sm ${badge.classes}`}
            role="status"
          >
            <span className={`h-2 w-2 rounded-full ${badge.dot}`} aria-hidden="true" />
            <span>{badge.label}</span>
          </div>

          <div
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
              isBackendOnline
                ? 'border-slate-200 bg-slate-50 text-slate-700'
                : 'border-amber-200 bg-amber-50 text-[#D97706]'
            }`}
          >
            <Server className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isBackendOnline ? 'Backend Online' : 'Backend Offline'}</span>
          </div>

          {isBackendOnline && providerStatus && (
            <>
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-medium ${
                  liveReady
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                    : 'border-teal-200 bg-teal-50 text-[#0F766E]'
                }`}
              >
                {liveReady ? (
                  <>
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                    <span>Live Processing Ready</span>
                  </>
                ) : (
                  <span>Demo Mode</span>
                )}
              </span>

              {!providerStatus.sarvam_configured && (
                <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-medium text-[#D97706]">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  <span>Sarvam Not Configured</span>
                </span>
              )}

              {!providerStatus.gemini_configured && (
                <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-medium text-[#D97706]">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  <span>Gemini Not Configured</span>
                </span>
              )}
            </>
          )}
        </div>
      </div>
    </header>
  );
}
