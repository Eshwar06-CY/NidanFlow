import { AlertTriangle, Info, MessageSquareText } from 'lucide-react';

export function TranscriptPanel({
  segments,
  interimText = '',
  noiseWarning,
  limitationNote,
  isLive,
  processingMode,
  speechProviderLabel,
  hasDiarizedSpeakers = false,
}) {
  const isLiveSarvam = processingMode === 'live' && segments.length > 0;
  const isBrowserFallback = isLive && !isLiveSarvam;

  return (
    <div className="flex flex-col rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <MessageSquareText className="h-4.5 w-4.5 text-[#0F766E]" aria-hidden="true" />
          <h3 className="text-base font-semibold text-slate-900">Consultation Transcript</h3>
          <span
            className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
              isLiveSarvam
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : isBrowserFallback
                ? 'border-teal-200 bg-teal-50 text-[#0F766E]'
                : 'border-slate-200 bg-slate-50 text-slate-600'
            }`}
          >
            {isLiveSarvam
              ? hasDiarizedSpeakers
                ? 'Sarvam Saaras Batch (Diarized)'
                : 'Live Sarvam Saaras Transcript'
              : isBrowserFallback
              ? speechProviderLabel || 'Browser Web Speech API (Fallback)'
              : 'Simulated Demo Transcript'}
          </span>
        </div>
        <span className="text-xs font-medium text-slate-500">
          {segments.length} {segments.length === 1 ? 'segment' : 'segments'}
        </span>
      </div>

      {hasDiarizedSpeakers && (
        <div className="mb-3 flex items-start gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#0F766E]" aria-hidden="true" />
          <span>
            Speaker diarization identifies distinct voices (e.g., Speaker 00, Speaker 01) but does
            not determine clinical roles (Doctor, Patient, or Caregiver).
          </span>
        </div>
      )}

      {limitationNote && (
        <div className="mb-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-[#D97706]">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{limitationNote}</span>
        </div>
      )}

      {noiseWarning && (
        <div
          role="alert"
          className="mb-4 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-[#D97706]"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{noiseWarning}</span>
        </div>
      )}

      {segments.length === 0 && !interimText ? (
        <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-6 text-center text-sm text-slate-500">
          {isLive
            ? 'Listening for speech. Multi-minute recordings (up to 10 min) are supported; clips over 30s route to Sarvam Batch Diarization on End & Review.'
            : 'Waiting for spoken segments...'}
        </div>
      ) : (
        <div className="max-h-72 space-y-3 overflow-y-auto pr-1">
          {segments.map((seg) => {
            const isSystem = seg.speaker === 'System';
            return (
              <div
                key={seg.id}
                className={`rounded-xl border p-3.5 ${
                  isSystem
                    ? 'border-amber-200 bg-amber-50/60'
                    : 'border-slate-200 bg-slate-50/60'
                }`}
              >
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span
                    className={`font-semibold ${
                      isSystem
                        ? 'text-[#D97706]'
                        : seg.speaker === 'Doctor' || seg.speaker === 'Speaker 00'
                        ? 'text-[#0F766E]'
                        : seg.speaker === 'Attendant'
                        ? 'text-indigo-700'
                        : 'text-slate-800'
                    }`}
                  >
                    {seg.speaker}
                    {seg.overlapping_speech ? ' • Overlap' : ''}
                    {seg.correction_status === 'CORRECTED' ? ' • Corrected' : ''}
                  </span>
                  <span className="font-mono text-slate-400">{seg.time}</span>
                </div>
                <p className="text-sm font-medium text-slate-900">{seg.text}</p>
                {seg.translation && (
                  <p className="mt-1 text-xs text-slate-500">{seg.translation}</p>
                )}
              </div>
            );
          })}

          {interimText && (
            <div className="rounded-xl border border-dashed border-teal-200 bg-teal-50/40 p-3.5">
              <div className="mb-1 flex items-center justify-between text-xs">
                <span className="font-semibold text-[#0F766E]">Recognizing (interim)...</span>
              </div>
              <p className="text-sm italic text-slate-700">{interimText}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
