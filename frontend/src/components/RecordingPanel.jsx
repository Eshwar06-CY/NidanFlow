import { useEffect, useRef, useState } from 'react';
import { AlertCircle, ArrowRight, Globe, Loader2, Mic, MicOff, Square } from 'lucide-react';
import { AudioWaveform } from './AudioWaveform';
import { TranscriptPanel } from './TranscriptPanel';
import { getLanguageLabel } from '../data/languages';

const WEB_SPEECH_LANG_MAP = {
  kn: 'kn-IN',
  hi: 'hi-IN',
  auto: 'en-IN',
};

function formatDuration(totalSeconds) {
  const mins = String(Math.floor(totalSeconds / 60)).padStart(2, '0');
  const secs = String(totalSeconds % 60).padStart(2, '0');
  return `${mins}:${secs}`;
}

export function RecordingPanel({
  consultation,
  selectedLanguage = 'auto',
  providerStatus,
  isProcessing,
  processingStatusText = '',
  processingError,
  onEndAndReview,
  onCancelToDashboard,
}) {
  const isDemo = !consultation.isLive;
  const liveSarvamReady = Boolean(providerStatus?.live_mode_ready);
  const maxClipSeconds = providerStatus?.max_consultation_duration_seconds || 600;
  const syncClipSeconds = providerStatus?.max_audio_duration_seconds || 30;

  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [isCapturing, setIsCapturing] = useState(isDemo);
  const [visibleSegmentsCount, setVisibleSegmentsCount] = useState(isDemo ? 1 : 0);
  const [micStatus, setMicStatus] = useState(isDemo ? 'demo' : 'requesting');
  const [micError, setMicError] = useState('');
  const [micRetryCount, setMicRetryCount] = useState(0);
  const [durationLimitNotice, setDurationLimitNotice] = useState('');

  // Live Web Speech API fallback state
  const [liveSegments, setLiveSegments] = useState([]);
  const [interimText, setInterimText] = useState('');
  const [speechStatus, setSpeechStatus] = useState(
    isDemo ? 'demo' : liveSarvamReady ? 'sarvam-pending' : 'initializing'
  );
  const [speechError, setSpeechError] = useState('');
  const [capturedBlobSize, setCapturedBlobSize] = useState(0);
  const [audioConditioningLabel, setAudioConditioningLabel] = useState('');
  const [vadActive, setVadActive] = useState(false);

  const mediaRecorderRef = useRef(null);
  const streamRef = useRef(null);
  const audioChunksRef = useRef([]);
  const recordedBlobRef = useRef(null);
  const recognitionRef = useRef(null);
  const elapsedRef = useRef(0);
  const audioContextRef = useRef(null);
  const vadTimerRef = useRef(null);

  useEffect(() => {
    elapsedRef.current = elapsedSeconds;
  }, [elapsedSeconds]);

  const stopSpeechRecognition = () => {
    if (recognitionRef.current) {
      try {
        recognitionRef.current.onend = null;
        recognitionRef.current.stop();
      } catch {
        // Ignore stop errors
      }
      recognitionRef.current = null;
    }
    setInterimText('');
  };

  const stopVad = () => {
    if (vadTimerRef.current) {
      window.clearInterval(vadTimerRef.current);
      vadTimerRef.current = null;
    }
    if (audioContextRef.current) {
      audioContextRef.current.close().catch(() => {});
      audioContextRef.current = null;
    }
    setVadActive(false);
  };

  const stopMediaCapture = () => {
    stopSpeechRecognition();
    stopVad();

    return new Promise((resolve) => {
      const recorder = mediaRecorderRef.current;
      const cleanupStream = () => {
        if (streamRef.current) {
          streamRef.current.getTracks().forEach((track) => track.stop());
          streamRef.current = null;
        }
        setIsCapturing(false);
        if (!isDemo && micStatus === 'recording') {
          setMicStatus('stopped');
        }
      };

      if (recorder && recorder.state !== 'inactive') {
        recorder.onstop = () => {
          const mimeType = recorder.mimeType || 'audio/webm';
          if (audioChunksRef.current.length > 0) {
            const blob = new Blob(audioChunksRef.current, { type: mimeType });
            recordedBlobRef.current = blob;
            setCapturedBlobSize(blob.size);
          }
          cleanupStream();
          resolve(recordedBlobRef.current);
        };
        try {
          recorder.stop();
        } catch {
          cleanupStream();
          resolve(recordedBlobRef.current);
        }
      } else {
        cleanupStream();
        resolve(recordedBlobRef.current);
      }
    });
  };

  // Initialize MediaRecorder and (when Sarvam is not configured) Web Speech API fallback
  useEffect(() => {
    if (isDemo) {
      return undefined;
    }

    let cancelled = false;
    audioChunksRef.current = [];
    recordedBlobRef.current = null;
    setCapturedBlobSize(0);
    setLiveSegments([]);
    setInterimText('');
    setSpeechError('');

    function startBrowserSpeechFallback() {
      if (liveSarvamReady) {
        setSpeechStatus('sarvam-pending');
        return;
      }

      const SpeechRecognition =
        typeof window !== 'undefined' &&
        (window.SpeechRecognition || window.webkitSpeechRecognition);

      if (!SpeechRecognition) {
        setSpeechStatus('unavailable');
        setSpeechError(
          'Browser Web Speech API is not supported in this browser. Audio is still captured via MediaRecorder, but live transcription requires Chrome/Edge or configured Sarvam + Gemini API keys.'
        );
        return;
      }

      const recognition = new SpeechRecognition();
      const targetLang = WEB_SPEECH_LANG_MAP[selectedLanguage] || 'en-IN';
      recognition.lang = targetLang;
      recognition.continuous = true;
      recognition.interimResults = true;

      recognition.onstart = () => {
        if (!cancelled) {
          setSpeechStatus('listening');
          setSpeechError('');
        }
      };

      recognition.onresult = (event) => {
        if (cancelled) return;
        let currentInterim = '';
        const newFinals = [];

        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const result = event.results[i];
          const text = (result[0]?.transcript || '').trim();
          if (!text) continue;

          if (result.isFinal) {
            newFinals.push({
              id: `live-seg-${Date.now()}-${i}`,
              time: formatDuration(elapsedRef.current),
              speaker: 'Captured Speech',
              text,
              translation: null,
            });
          } else {
            currentInterim += (currentInterim ? ' ' : '') + text;
          }
        }

        if (newFinals.length > 0) {
          setLiveSegments((prev) => [...prev, ...newFinals]);
        }
        setInterimText(currentInterim);
      };

      recognition.onerror = (event) => {
        if (cancelled) return;
        if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
          setSpeechStatus('error');
          setSpeechError('Speech recognition permission was denied by the browser.');
        } else if (event.error === 'network') {
          setSpeechStatus('error');
          setSpeechError(
            'Browser Web Speech API encountered a network error. Audio is still being captured by MediaRecorder.'
          );
        } else if (event.error !== 'no-speech' && event.error !== 'aborted') {
          setSpeechStatus('error');
          setSpeechError(`Speech recognition error: ${event.error}.`);
        }
      };

      recognition.onend = () => {
        if (!cancelled && mediaRecorderRef.current?.state === 'recording') {
          try {
            recognition.start();
          } catch {
            // Ignore restart race if stopping
          }
        }
      };

      recognitionRef.current = recognition;
      try {
        recognition.start();
      } catch (err) {
        setSpeechStatus('error');
        setSpeechError(`Unable to start Web Speech API: ${err?.message || 'unknown error'}`);
      }
    }

    async function acquireConditionedStream() {
      const conditionedConstraints = {
        audio: {
          noiseSuppression: true,
          echoCancellation: true,
          autoGainControl: true,
        },
      };
      try {
        const s = await navigator.mediaDevices.getUserMedia(conditionedConstraints);
        if (!cancelled) {
          setAudioConditioningLabel('Browser Audio Conditioning (NS + EC + AGC)');
        }
        return s;
      } catch (err) {
        if (err?.name === 'OverconstrainedError' || err?.name === 'TypeError') {
          const fallbackStream = await navigator.mediaDevices.getUserMedia({ audio: true });
          if (!cancelled) {
            setAudioConditioningLabel('Standard Mic Capture (conditioning unsupported)');
          }
          return fallbackStream;
        }
        throw err;
      }
    }

    function startWebAudioVad(stream) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      try {
        const ctx = new AudioCtx();
        const source = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 512;
        source.connect(analyser);
        audioContextRef.current = ctx;

        const dataArray = new Uint8Array(analyser.fftSize);
        vadTimerRef.current = window.setInterval(() => {
          analyser.getByteTimeDomainData(dataArray);
          let sumSq = 0;
          for (let i = 0; i < dataArray.length; i += 1) {
            const norm = (dataArray[i] - 128) / 128;
            sumSq += norm * norm;
          }
          const rms = Math.sqrt(sumSq / dataArray.length);
          setVadActive(rms > 0.02);
        }, 150);
      } catch {
        // Non-fatal if Web Audio VAD cannot initialize
      }
    }

    async function startMicrophone() {
      if (!consultation?.consent?.recordingConsented) {
        if (!cancelled) {
          setMicStatus('denied');
          setMicError('Patient consent is required before accessing the microphone.');
          setIsCapturing(false);
        }
        return;
      }

      if (
        !navigator.mediaDevices ||
        !navigator.mediaDevices.getUserMedia ||
        typeof MediaRecorder === 'undefined'
      ) {
        if (!cancelled) {
          setMicStatus('error');
          setMicError('Microphone capture (MediaRecorder) is not supported in this browser.');
          setIsCapturing(false);
        }
        return;
      }

      try {
        const stream = await acquireConditionedStream();
        if (cancelled) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }

        streamRef.current = stream;
        startWebAudioVad(stream);
        const preferredMimeTypes = [
          'audio/webm;codecs=opus',
          'audio/webm',
          'audio/ogg;codecs=opus',
          'audio/mp4',
        ];
        const supportedMimeType =
          typeof MediaRecorder.isTypeSupported === 'function'
            ? preferredMimeTypes.find((type) => MediaRecorder.isTypeSupported(type)) || ''
            : '';
        const recorder = supportedMimeType
          ? new MediaRecorder(stream, { mimeType: supportedMimeType })
          : new MediaRecorder(stream);
        mediaRecorderRef.current = recorder;

        recorder.ondataavailable = (event) => {
          if (event.data && event.data.size > 0) {
            audioChunksRef.current.push(event.data);
            setCapturedBlobSize((prev) => prev + event.data.size);
          }
        };

        recorder.start(250);
        setMicStatus('recording');
        setMicError('');
        setIsCapturing(true);
        startBrowserSpeechFallback();
      } catch (err) {
        if (!cancelled) {
          setIsCapturing(false);
          if (err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError') {
            setMicStatus('denied');
            setMicError(
              'Microphone permission was denied. Please allow microphone access in your browser settings to record audio, or use a Demo Consultation.'
            );
          } else {
            setMicStatus('error');
            setMicError(
              `Unable to access microphone (${err?.message || 'hardware unavailable'}).`
            );
          }
        }
      }
    }

    startMicrophone();

    return () => {
      cancelled = true;
      stopSpeechRecognition();
      stopVad();
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        try {
          mediaRecorderRef.current.stop();
        } catch {
          // Ignore cleanup errors
        }
      }
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
      }
    };
  }, [isDemo, liveSarvamReady, selectedLanguage, micRetryCount]);

  useEffect(() => {
    if (!isCapturing) {
      return undefined;
    }

    const timer = window.setInterval(() => {
      setElapsedSeconds((prev) => {
        const next = prev + 1;
        if (!isDemo && next >= maxClipSeconds) {
          setDurationLimitNotice(
            `Reached the ${Math.round(maxClipSeconds / 60)}-minute (${maxClipSeconds}s) consultation recording limit. Recording stopped automatically.`
          );
          stopMediaCapture();
          return maxClipSeconds;
        }
        return next;
      });
    }, 1000);

    return () => window.clearInterval(timer);
  }, [isCapturing, isDemo, maxClipSeconds]);

  useEffect(() => {
    if (!isDemo || !isCapturing) {
      return undefined;
    }

    const total = (consultation?.transcript || []).length;
    if (visibleSegmentsCount >= total) {
      return undefined;
    }

    const timer = window.setTimeout(() => {
      setVisibleSegmentsCount((prev) => Math.min(prev + 1, total));
    }, 1400);

    return () => window.clearTimeout(timer);
  }, [isDemo, isCapturing, visibleSegmentsCount, consultation.transcript.length]);

  const visibleSegments = isDemo
    ? consultation.transcript.slice(0, visibleSegmentsCount)
    : liveSegments;

  const handleStopRecording = async () => {
    await stopMediaCapture();
    if (isDemo) {
      setVisibleSegmentsCount(consultation.transcript.length);
    }
  };

  const handleEndAndReview = async () => {
    const blob = await stopMediaCapture();
    onEndAndReview({
      audioBlob: blob,
      durationSeconds: elapsedSeconds,
      liveTranscriptSegments: liveSegments,
    });
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              {isCapturing ? (
                <span className="inline-flex items-center gap-2 rounded-full border border-red-200 bg-red-50 px-3 py-1 text-xs font-semibold text-red-700">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-red-600" aria-hidden="true" />
                  {isDemo ? 'Simulated Listening' : 'Live Recording'}
                </span>
              ) : (
                <span className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-700">
                  <MicOff className="h-3.5 w-3.5" aria-hidden="true" />
                  {micStatus === 'denied' || micStatus === 'error' ? 'Capture Blocked' : 'Recording Stopped'}
                </span>
              )}

              <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700">
                <Globe className="h-3.5 w-3.5 text-[#0F766E]" aria-hidden="true" />
                {getLanguageLabel(selectedLanguage)}
              </span>

              {!isDemo && (
                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                  {liveSarvamReady
                    ? 'Provider: Sarvam Saaras (Preferred)'
                    : 'STT Fallback: Browser Web Speech API'}
                </span>
              )}

              {!isDemo && capturedBlobSize > 0 && (
                <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">
                  Audio captured ({Math.max(1, Math.round(capturedBlobSize / 1024))} KB)
                </span>
              )}

              {!isDemo && audioConditioningLabel && (
                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                  {audioConditioningLabel}
                </span>
              )}

              {!isDemo && (
                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                  {`Max ${Math.round(maxClipSeconds / 60)} min (<=30s Sync / >30s Batch)`}
                </span>
              )}

              {!isDemo && isCapturing && (
                <span
                  className={`rounded-full border px-2.5 py-1 text-xs font-medium ${
                    vadActive
                      ? 'border-teal-200 bg-teal-50 text-[#0F766E]'
                      : 'border-slate-200 bg-slate-50 text-slate-500'
                  }`}
                >
                  {vadActive ? 'VAD: Speech Detected' : 'VAD: Ambient / Silence'}
                </span>
              )}
            </div>

            <h2 className="pt-1 text-xl font-semibold text-slate-900">
              {consultation.title}
            </h2>
          </div>

          <div className="flex items-center gap-3">
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-center">
              <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
                Duration
              </span>
              <span className="font-mono text-lg font-semibold text-slate-900">
                {formatDuration(elapsedSeconds)}
              </span>
            </div>
          </div>
        </div>

        {micError && (
          <div
            role="alert"
            className="mt-4 flex flex-wrap items-start justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-[#D97706]"
          >
            <div className="flex items-start gap-2.5">
              <AlertCircle className="mt-0.5 h-4.5 w-4.5 shrink-0" aria-hidden="true" />
              <div>
                <p className="font-semibold">Microphone Access Required</p>
                <p className="mt-0.5">{micError}</p>
              </div>
            </div>
            {!isDemo && (
              <button
                type="button"
                onClick={() => {
                  setMicError('');
                  setMicStatus('requesting');
                  setMicRetryCount((n) => n + 1);
                }}
                className="cursor-pointer rounded-lg border border-amber-300 bg-white px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100"
              >
                Retry Microphone
              </button>
            )}
          </div>
        )}

        {speechError && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-[#D97706]"
          >
            <AlertCircle className="mt-0.5 h-4.5 w-4.5 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">Speech Recognition Notice ({speechStatus})</p>
              <p className="mt-0.5">{speechError}</p>
            </div>
          </div>
        )}

        {durationLimitNotice && (
          <div
            role="status"
            className="mt-4 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-[#D97706]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{durationLimitNotice}</span>
          </div>
        )}

        {processingError && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-[#D97706]"
          >
            <AlertCircle className="mt-0.5 h-4.5 w-4.5 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">Live Pipeline Notice</p>
              <p className="mt-0.5">{processingError}</p>
            </div>
          </div>
        )}

        <div className="mt-5">
          <AudioWaveform isActive={isCapturing} />
        </div>

        <div className="mt-5 flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-slate-500">Detected Signals:</span>
          {(consultation?.detectedPills || []).map((pill) => (
            <span
              key={pill.label}
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
                pill.tone === 'amber'
                  ? 'border-amber-200 bg-amber-50 text-[#D97706]'
                  : pill.tone === 'teal'
                  ? 'border-teal-200 bg-teal-50 text-[#0F766E]'
                  : 'border-slate-200 bg-slate-50 text-slate-700'
              }`}
            >
              <span className="text-slate-500">{pill.label}:</span>
              <span className="font-semibold">{pill.value}</span>
            </span>
          ))}
        </div>

        <div className="mt-6 flex flex-col gap-3 border-t border-slate-100 pt-5 sm:flex-row sm:items-center sm:justify-between">
          <button
            type="button"
            disabled={isProcessing}
            onClick={async () => {
              await stopMediaCapture();
              onCancelToDashboard();
            }}
            className="cursor-pointer rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
          >
            Back to Dashboard
          </button>

          <div className="flex flex-col gap-3 sm:flex-row">
            {isCapturing && (
              <button
                type="button"
                disabled={isProcessing}
                onClick={handleStopRecording}
                className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-slate-800 transition hover:bg-slate-50 disabled:opacity-50"
              >
                <Square className="h-4 w-4 text-red-600" aria-hidden="true" />
                <span>Stop Recording</span>
              </button>
            )}

            <button
              type="button"
              disabled={isProcessing}
              onClick={handleEndAndReview}
              className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#0F766E] px-6 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-teal-800 disabled:cursor-wait disabled:opacity-75"
            >
              {isProcessing ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  <span>{processingStatusText || 'Processing Consultation...'}</span>
                </>
              ) : (
                <>
                  <Mic className="h-4 w-4" aria-hidden="true" />
                  <span>End and Review</span>
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </>
              )}
            </button>
          </div>
        </div>
      </section>

      <TranscriptPanel
        segments={visibleSegments}
        interimText={interimText}
        noiseWarning={consultation.noiseWarning}
        limitationNote={consultation.limitationNote}
        isLive={consultation.isLive}
        processingMode={consultation.processingMode}
        hasDiarizedSpeakers={Boolean(consultation.hasDiarizedSpeakers)}
        speechProviderLabel={
          liveSarvamReady
            ? 'Sarvam Saaras (Preferred)'
            : 'Browser Web Speech API (Fallback)'
        }
      />
    </div>
  );
}
