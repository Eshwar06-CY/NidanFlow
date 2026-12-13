import { Link } from 'react-router-dom';
import { ArrowLeft, CheckCircle2, Server, Stethoscope } from 'lucide-react';

const STATE_BADGES = {
  IDLE: {
    label: 'Ready',
    classes: 'border-[#0F766E]/30 bg-[#E6EFEA] text-[#0F766E]',
    dot: 'bg-[#0F766E]',
  },
  LISTENING: {
    label: 'Listening',
    classes: 'border-amber-300 bg-amber-50 text-amber-900',
    dot: 'bg-amber-600 animate-pulse',
  },
  SPEAKER_MAPPING: {
    label: 'Speaker Review',
    classes: 'border-[#0F766E]/30 bg-[#E6EFEA] text-[#0F766E]',
    dot: 'bg-[#0F766E]',
  },
  REVIEW: {
    label: 'Clinical Review',
    classes: 'border-[#E4DDD0] bg-[#F2EDE3] text-[#0F1E2E]',
    dot: 'bg-[#0F1E2E]',
  },
  AUDIO_READY: {
    label: 'Approved & Audio Ready',
    classes: 'border-emerald-300 bg-emerald-50 text-emerald-800',
    dot: 'bg-emerald-600',
  },
};

export function AppHeader({
  consultationState,
  apiHealth,
  providerStatus,
  workspaceMode = 'DEMO',
  clinicName = '',
  doctorName = '',
}) {
  const isBackendOnline = apiHealth?.status === 'ok';
  const badge = STATE_BADGES[consultationState] || STATE_BADGES.IDLE;
  const liveReady = Boolean(providerStatus?.live_mode_ready);

  return (
    <header className="border-b border-[#E4DDD0] bg-white">
      <div className="mx-auto flex max-w-6xl flex-col gap-3 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
        <div className="flex items-center gap-3">
          <Link
            to="/clinic/dashboard"
            className="flex h-10 w-10 shrink-0 items-center justify-center border border-[#0F766E]/25 bg-[#E6EFEA] text-[#0F766E]"
            title="Return to Clinic Dashboard"
          >
            <Stethoscope className="h-5 w-5" aria-hidden="true" />
          </Link>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-editorial text-2xl leading-none text-[#0F1E2E]">NidanFlow</h1>
              <span
                className={`px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
                  workspaceMode === 'LIVE'
                    ? 'border border-[#0F766E]/30 bg-[#E6EFEA] text-[#0F766E]'
                    : 'border border-amber-300 bg-amber-50 text-amber-900'
                }`}
              >
                {workspaceMode === 'LIVE' ? 'Live Clinic Mode' : 'Demo Mode'}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-[#4A5A6A]">
              {workspaceMode === 'LIVE' && clinicName
                ? `${clinicName}${doctorName ? ` · ${doctorName}` : ''}`
                : 'Clinical Consultation Workspace'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/clinic/dashboard"
            className="inline-flex items-center gap-1.5 border border-[#E4DDD0] bg-[#FAF7F2] px-3 py-1.5 text-xs font-medium text-[#0F1E2E] hover:border-[#0F766E]"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Clinic Dashboard</span>
          </Link>

          <div
            className={`inline-flex items-center gap-1.5 border px-2.5 py-1.5 text-xs font-medium ${badge.classes}`}
            role="status"
          >
            <span className={`h-2 w-2 rounded-full ${badge.dot}`} aria-hidden="true" />
            <span>{badge.label}</span>
          </div>

          <div
            className={`inline-flex items-center gap-1.5 border px-2.5 py-1.5 text-xs font-medium ${
              isBackendOnline
                ? 'border-[#E4DDD0] bg-[#FAF7F2] text-[#0F1E2E]'
                : 'border-amber-300 bg-amber-50 text-amber-900'
            }`}
          >
            <Server className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isBackendOnline ? 'API Connected' : 'API Offline'}</span>
          </div>

          {isBackendOnline && liveReady && (
            <span className="inline-flex items-center gap-1 border border-emerald-300 bg-emerald-50 px-2.5 py-1.5 text-xs font-medium text-emerald-800">
              <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
              <span>Speech Ready</span>
            </span>
          )}
        </div>
      </div>
    </header>
  );
}
