import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  History,
  Loader2,
  Mic,
  Send,
  ShieldCheck,
  Square,
  X,
} from 'lucide-react';
import {
  applyVoiceCorrection,
  interpretVoiceCorrection,
  transcribeVoiceCorrection,
} from '../services/consultationService';

export function VoiceCorrectionPanel({
  consultationId,
  clinicalNote,
  selectedLanguage = 'auto',
  providerStatus,
  auditEvents = [],
  onCorrectionApplied,
}) {
  const [isRecording, setIsRecording] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [commandText, setCommandText] = useState('');
  const [isInterpreting, setIsInterpreting] = useState(false);
  const [isApplying, setIsApplying] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [proposedCommand, setProposedCommand] = useState(null);

  const streamRef = useRef(null);
  const recorderRef = useRef(null);
  const chunksRef = useRef([]);
  const elapsedRef = useRef(0);

  useEffect(() => {
    elapsedRef.current = elapsedSeconds;
  }, [elapsedSeconds]);

  useEffect(() => {
    if (!isRecording) return undefined;
    const id = window.setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(id);
  }, [isRecording]);

  useEffect(() => {
    return () => {
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
      }
    };
  }, []);

  const stopStream = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
  };

  const runInterpret = async (textToInterpret) => {
    const cleaned = (textToInterpret || '').trim();
    if (!cleaned) {
      setErrorMsg('Speak or enter a clinician correction command first.');
      return;
    }
    setIsInterpreting(true);
    setErrorMsg('');
    try {
      const resp = await interpretVoiceCorrection({
        consultationId,
        commandText: cleaned,
        clinicalNote,
      });
      setProposedCommand(resp.command);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setIsInterpreting(false);
    }
  };

  const handleStartPushToTalk = async () => {
    setErrorMsg('');
    setProposedCommand(null);
    setElapsedSeconds(0);

    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setErrorMsg(
        'Microphone capture is unavailable in this browser. Type your correction command below to preview.'
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;
      chunksRef.current = [];

      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : MediaRecorder.isTypeSupported('audio/webm')
        ? 'audio/webm'
        : '';
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);

      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) chunksRef.current.push(e.data);
      };

      recorder.onstop = async () => {
        const blob = new Blob(chunksRef.current, {
          type: recorder.mimeType || 'audio/webm',
        });
        stopStream();
        setIsRecording(false);

        if (blob.size === 0) {
          setErrorMsg('No audio captured. Try again or type the command below.');
          return;
        }

        if (!providerStatus?.sarvam_configured) {
          setErrorMsg(
            'Sarvam STT is not configured; enter or edit your spoken command below to interpret.'
          );
          return;
        }

        setIsInterpreting(true);
        try {
          const lang = selectedLanguage === 'auto' ? 'en' : selectedLanguage;
          const sttResp = await transcribeVoiceCorrection({
            audioBlob: blob,
            language: lang,
            durationSeconds: Math.max(1, elapsedRef.current),
          });
          setCommandText(sttResp.command_text);
          const interpResp = await interpretVoiceCorrection({
            consultationId,
            commandText: sttResp.command_text,
            clinicalNote,
          });
          setProposedCommand(interpResp.command);
        } catch (err) {
          setErrorMsg(err.message);
        } finally {
          setIsInterpreting(false);
        }
      };

      recorderRef.current = recorder;
      recorder.start(250);
      setIsRecording(true);
    } catch (err) {
      stopStream();
      setErrorMsg(
        err?.message || 'Microphone permission denied. Type your correction command below.'
      );
    }
  };

  const handleStopPushToTalk = () => {
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      recorderRef.current.stop();
    } else {
      stopStream();
      setIsRecording(false);
    }
  };

  const handleConfirmApply = async () => {
    if (!proposedCommand) return;
    setIsApplying(true);
    setErrorMsg('');
    try {
      const applyResp = await applyVoiceCorrection({
        consultationId,
        commandId: proposedCommand.command_id,
        clinicianConfirmed: true,
        command: proposedCommand,
        clinicalNote,
      });
      setProposedCommand(null);
      setCommandText('');
      onCorrectionApplied(applyResp);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setIsApplying(false);
    }
  };

  const handleReject = () => {
    setProposedCommand(null);
    setErrorMsg('');
  };

  const isReady = proposedCommand?.interpretation_status === 'READY_FOR_CONFIRMATION';

  return (
    <section
      aria-labelledby="voice-correction-heading"
      className="rounded-2xl border border-teal-200 bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-teal-50 text-[#0F766E]">
            <Mic className="h-4 w-4" aria-hidden="true" />
          </div>
          <div>
            <h3 id="voice-correction-heading" className="text-sm font-semibold text-slate-900">
              Clinician Voice Correction (Push-to-Talk)
            </h3>
            <p className="text-xs text-slate-500">
              Issue a spoken command to propose a structured edit. Changes apply only after your
              explicit confirmation.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {!isRecording ? (
            <button
              type="button"
              disabled={isInterpreting || isApplying}
              onClick={handleStartPushToTalk}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-[#0F766E] px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-teal-800 disabled:opacity-50"
            >
              <Mic className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Start Voice Command</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={handleStopPushToTalk}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-700 transition hover:bg-red-100"
            >
              <Square className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Stop &amp; Interpret ({elapsedSeconds}s)</span>
            </button>
          )}
        </div>
      </div>

      <div className="mt-3 flex flex-col gap-2 sm:flex-row">
        <input
          type="text"
          aria-label="Clinician correction command"
          value={commandText}
          onChange={(e) => setCommandText(e.target.value)}
          placeholder="e.g. Change Demo-Antacid Suspension duration to 7 days"
          className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
        />
        <button
          type="button"
          disabled={isInterpreting || isApplying || isRecording || !commandText.trim()}
          onClick={() => runInterpret(commandText)}
          className="inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-xs font-semibold text-slate-700 transition hover:border-[#0F766E] hover:text-[#0F766E] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isInterpreting ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              <span>Interpreting...</span>
            </>
          ) : (
            <>
              <Send className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Interpret Command</span>
            </>
          )}
        </button>
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-[#D97706]"
        >
          {errorMsg}
        </div>
      )}

      {proposedCommand && (
        <div className="mt-4 space-y-3 rounded-xl border border-teal-200 bg-teal-50/40 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                Proposed Correction Preview ({proposedCommand.action})
              </span>
            </div>
            <span
              className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                isReady
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                  : 'border-amber-200 bg-amber-50 text-[#D97706]'
              }`}
            >
              {proposedCommand.interpretation_status}
            </span>
          </div>

          <p className="text-xs text-slate-600">
            <strong>Spoken Command:</strong> “{proposedCommand.source_command_text}”
          </p>

          <div className="grid grid-cols-1 gap-2 rounded-lg border border-slate-200 bg-white p-3 text-xs sm:grid-cols-2">
            <div>
              <span className="block font-semibold uppercase tracking-wider text-slate-400">
                Original ({proposedCommand.target_entity} • {proposedCommand.target_field})
              </span>
              <span className="mt-0.5 block font-medium text-slate-700">
                {proposedCommand.current_value || 'Empty / Not set'}
              </span>
            </div>
            <div>
              <span className="block font-semibold uppercase tracking-wider text-[#0F766E]">
                Proposed
              </span>
              <span className="mt-0.5 block font-semibold text-slate-900">
                {proposedCommand.proposed_value || 'Clarification needed'}
              </span>
            </div>
          </div>

          {proposedCommand.original_provenance && (
            <p className="text-[11px] text-slate-600">
              <strong>Original Provenance:</strong> {proposedCommand.original_provenance.source_role}{' '}
              {proposedCommand.original_provenance.source_segment_ids?.length > 0
                ? `(${proposedCommand.original_provenance.source_segment_ids.join(', ')})`
                : ''}
            </p>
          )}

          {proposedCommand.clarification_message && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-[#D97706]"
            >
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{proposedCommand.clarification_message}</span>
            </div>
          )}

          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              disabled={isApplying}
              onClick={handleReject}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Reject</span>
            </button>
            <button
              type="button"
              disabled={!isReady || isApplying}
              onClick={handleConfirmApply}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isApplying ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  <span>Applying...</span>
                </>
              ) : (
                <>
                  <Check className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Confirm &amp; Apply</span>
                </>
              )}
            </button>
          </div>
        </div>
      )}

      {auditEvents.length > 0 && (
        <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs">
          <div className="mb-1 flex items-center gap-1.5 font-semibold uppercase tracking-wider text-slate-500">
            <History className="h-3.5 w-3.5 text-[#0F766E]" aria-hidden="true" />
            <span>Confirmed Voice Corrections ({auditEvents.length})</span>
          </div>
          <ul className="space-y-1 text-slate-600">
            {auditEvents.map((ev) => (
              <li key={ev.command_id}>
                <strong>{ev.target_entity}</strong> ({ev.target_field}):{' '}
                {ev.current_value || '—'} → <strong>{ev.proposed_value}</strong>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
