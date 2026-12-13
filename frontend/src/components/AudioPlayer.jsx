import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Globe,
  Home,
  Loader2,
  Pause,
  Play,
  Share2,
  Subtitles,
  Volume2,
} from 'lucide-react';
import { getLanguageLabel } from '../data/languages';
import { synthesizePatientAudio } from '../services/consultationService';
import {
  base64ToAudioBlob,
  buildStructuredPatientCareSummary,
  createShareableAudioFile,
  detectFileShareSupport,
  downloadAudioBlob,
} from '../services/patientCareSharing';

const SPEECH_LANG_MAP = {
  kn: 'kn-IN',
  'kn-IN': 'kn-IN',
  hi: 'hi-IN',
  'hi-IN': 'hi-IN',
  auto: 'kn-IN',
};

export function AudioPlayer({
  consultation,
  isApproved,
  providerStatus,
  onBackToReview,
  onReturnToDashboard,
}) {
  const [isPlaying, setIsPlaying] = useState(false);
  const [isSynthesizing, setIsSynthesizing] = useState(false);
  const [isSharing, setIsSharing] = useState(false);
  const [showEnglishSubtitle, setShowEnglishSubtitle] = useState(true);
  const [activeProviderLabel, setActiveProviderLabel] = useState(
    providerStatus?.sarvam_configured
      ? 'Sarvam Bulbul v4 Flash (ready)'
      : 'Browser Speech Synthesis (Fallback)'
  );
  const [ttsNotice, setTtsNotice] = useState('');
  const [shareNotice, setShareNotice] = useState('');
  const [copiedSummary, setCopiedSummary] = useState(false);
  const [cachedAudio, setCachedAudio] = useState(null);

  const audioElementRef = useRef(null);
  const fileShareSupported = useMemo(() => detectFileShareSupport(), []);

  const speechSupported =
    typeof window !== 'undefined' && 'speechSynthesis' in window;

  const structuredCareSummary = useMemo(
    () => (isApproved ? buildStructuredPatientCareSummary(consultation) : ''),
    [consultation, isApproved]
  );

  // Clear cached audio if approval is revoked or consultation changes
  useEffect(() => {
    if (!isApproved) {
      setCachedAudio(null);
    }
  }, [isApproved, consultation?.id]);

  useEffect(() => {
    return () => {
      if (speechSupported) {
        window.speechSynthesis.cancel();
      }
      if (audioElementRef.current) {
        audioElementRef.current.pause();
        audioElementRef.current = null;
      }
    };
  }, [speechSupported]);

  const stopAllAudio = () => {
    if (speechSupported) {
      window.speechSynthesis.cancel();
    }
    if (audioElementRef.current) {
      audioElementRef.current.pause();
      audioElementRef.current.currentTime = 0;
    }
    setIsPlaying(false);
  };

  /**
   * Reuse cached Sarvam Bulbul audio or synthesize once via the existing approval-gated endpoint.
   */
  const ensureSarvamAudioBlob = async () => {
    if (!isApproved) {
      throw new Error('Clinician approval is required before audio synthesis or sharing.');
    }

    if (cachedAudio && cachedAudio.consultationId === consultation.id) {
      return cachedAudio;
    }

    if (!providerStatus?.sarvam_configured) {
      return null;
    }

    const summaryLang = consultation.patientSummary.language || 'kn';
    if (summaryLang === 'en' || summaryLang === 'en-IN') {
      return null;
    }

    const textToSpeak =
      consultation.patientSummary.localizedText ||
      consultation.patientSummary.englishText;
    const langCode = SPEECH_LANG_MAP[summaryLang] || 'kn-IN';

    const result = await synthesizePatientAudio({
      consultationId: consultation.id,
      text: textToSpeak,
      languageCode: langCode,
      patientSummary: consultation.patientSummary,
      prescription: consultation.clinicalNote?.prescription || [],
      speakerMappings: consultation.speakerMappings || [],
    });

    if (result.audio_base64 && !result.fallback_recommended) {
      const contentType = result.content_type || 'audio/wav';
      const blob = base64ToAudioBlob(result.audio_base64, contentType);
      const entry = {
        consultationId: consultation.id,
        base64: result.audio_base64,
        contentType,
        blob,
      };
      setCachedAudio(entry);
      return entry;
    }

    return null;
  };

  const playWithBrowserFallback = (textToSpeak, langCode, reasonMessage) => {
    setActiveProviderLabel('Browser Speech Synthesis (Fallback)');
    if (reasonMessage) {
      setTtsNotice(reasonMessage);
    }

    if (!speechSupported) {
      setTtsNotice('Browser Speech Synthesis is not supported in this browser.');
      return;
    }

    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(textToSpeak);
    utterance.lang = langCode;
    utterance.rate = 0.95;

    utterance.onend = () => setIsPlaying(false);
    utterance.onerror = () => {
      setIsPlaying(false);
      setTtsNotice(
        'Browser speech synthesis could not play the regional voice; verify system TTS voices or read the on-screen summary.'
      );
    };

    setIsPlaying(true);
    window.speechSynthesis.speak(utterance);
  };

  const handlePlay = async () => {
    if (!isApproved) return;

    const textToSpeak =
      consultation.patientSummary.localizedText ||
      consultation.patientSummary.englishText;
    const langCode =
      SPEECH_LANG_MAP[consultation.patientSummary.language] || 'kn-IN';

    if (audioElementRef.current && audioElementRef.current.paused && audioElementRef.current.src) {
      try {
        await audioElementRef.current.play();
        setIsPlaying(true);
        return;
      } catch {
        // Fall through to re-synthesize
      }
    }

    if (speechSupported && window.speechSynthesis.paused && !isPlaying) {
      window.speechSynthesis.resume();
      setIsPlaying(true);
      return;
    }

    if (providerStatus?.sarvam_configured) {
      setIsSynthesizing(true);
      setTtsNotice('');
      try {
        const audioEntry = await ensureSarvamAudioBlob();
        if (audioEntry) {
          const audio = new Audio(
            `data:${audioEntry.contentType};base64,${audioEntry.base64}`
          );
          audioElementRef.current = audio;
          audio.onended = () => setIsPlaying(false);
          audio.onerror = () => {
            playWithBrowserFallback(
              textToSpeak,
              langCode,
              'Could not decode Sarvam audio; switched to browser speech synthesis fallback.'
            );
          };
          setActiveProviderLabel('Sarvam Bulbul v4 Flash');
          setIsPlaying(true);
          await audio.play();
          setIsSynthesizing(false);
          return;
        }

        setIsSynthesizing(false);
        playWithBrowserFallback(
          textToSpeak,
          langCode,
          'Regional Sarvam TTS unavailable; using browser speech synthesis fallback.'
        );
        return;
      } catch (err) {
        setIsSynthesizing(false);
        playWithBrowserFallback(
          textToSpeak,
          langCode,
          `${err.message} Switched to browser speech synthesis fallback.`
        );
        return;
      }
    }

    playWithBrowserFallback(
      textToSpeak,
      langCode,
      'Sarvam TTS is not configured. Using browser speech synthesis fallback.'
    );
  };

  const handlePause = () => {
    if (audioElementRef.current && !audioElementRef.current.paused) {
      audioElementRef.current.pause();
      setIsPlaying(false);
      return;
    }
    if (speechSupported && window.speechSynthesis.speaking) {
      window.speechSynthesis.pause();
      setIsPlaying(false);
    }
  };

  const handleShareAudioAndSummary = async () => {
    if (!isApproved) return;
    setIsSharing(true);
    setShareNotice('');

    try {
      let audioEntry = null;
      if (providerStatus?.sarvam_configured) {
        audioEntry = await ensureSarvamAudioBlob();
      }

      if (audioEntry && fileShareSupported) {
        const audioFile = createShareableAudioFile(audioEntry.blob, consultation);
        if (navigator.canShare({ files: [audioFile] })) {
          await navigator.share({
            title: `NidanFlow Patient Care — ${consultation.title}`,
            text: structuredCareSummary,
            files: [audioFile],
          });
          setShareNotice('Opened native share sheet with regional audio file and patient summary.');
          setIsSharing(false);
          return;
        }
      }

      // Desktop / non-file-share fallback: open WhatsApp with complete structured summary
      const url = `https://wa.me/?text=${encodeURIComponent(structuredCareSummary)}`;
      window.open(url, '_blank', 'noopener,noreferrer');
      setShareNotice(
        audioEntry
          ? 'Opened WhatsApp with the structured care summary. Audio file attachment via Web Share API is not supported on this browser — use "Download Audio" to attach the .wav file manually.'
          : 'Opened WhatsApp with the structured care summary (regional Sarvam audio unavailable in fallback mode).'
      );
    } catch (err) {
      if (err?.name !== 'AbortError') {
        setShareNotice(`Unable to complete sharing: ${err.message}`);
      }
    } finally {
      setIsSharing(false);
    }
  };

  const handleDownloadAudio = async () => {
    if (!isApproved) return;
    setIsSharing(true);
    setShareNotice('');

    try {
      const audioEntry = await ensureSarvamAudioBlob();
      if (!audioEntry) {
        setShareNotice(
          'Downloadable regional audio is unavailable because Sarvam TTS is not configured.'
        );
        return;
      }
      const filename = downloadAudioBlob(audioEntry.blob, consultation);
      setShareNotice(`Downloaded ${filename}. You can attach it in WhatsApp Web or Desktop.`);
    } catch (err) {
      setShareNotice(`Audio download failed: ${err.message}`);
    } finally {
      setIsSharing(false);
    }
  };

  const handleCopySummary = async () => {
    if (!isApproved) return;
    try {
      await navigator.clipboard.writeText(structuredCareSummary);
      setCopiedSummary(true);
      setShareNotice('Copied complete structured patient care summary to clipboard.');
      window.setTimeout(() => setCopiedSummary(false), 2500);
    } catch {
      setShareNotice('Clipboard access was denied by the browser.');
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700">
              <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-xl font-semibold text-slate-900">
                Approved Patient Summary &amp; Audio
              </h2>
              <p className="text-xs text-slate-500">
                Clinician-approved summary ready for playback and patient care sharing
              </p>
            </div>
          </div>

          <span className="inline-flex items-center gap-1.5 rounded-full border border-teal-200 bg-teal-50 px-3 py-1 text-xs font-semibold text-[#0F766E]">
            <Globe className="h-3.5 w-3.5" aria-hidden="true" />
            {getLanguageLabel(consultation.patientSummary.language)}
          </span>
        </div>

        <div className="mt-6 space-y-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Approved Summary ({getLanguageLabel(consultation.patientSummary.language)})
            </p>
            <p className="mt-2 text-base leading-relaxed text-slate-900">
              {consultation.patientSummary.localizedText}
            </p>

            {showEnglishSubtitle && (
              <div className="mt-4 border-t border-slate-200 pt-3">
                <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  English Subtitle
                </p>
                <p className="mt-1 text-sm leading-relaxed text-slate-600">
                  {consultation.patientSummary.englishText}
                </p>
              </div>
            )}

            <div className="mt-4 border-t border-slate-200 pt-3">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Structured Patient Care Package Preview
              </p>
              <pre className="mt-1.5 whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-600">
                {structuredCareSummary}
              </pre>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-full bg-teal-50 text-[#0F766E]">
                  <Volume2 className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <p className="text-sm font-semibold text-slate-900">
                    Patient Audio Playback
                  </p>
                  <p className="text-xs text-slate-500">
                    Provider: <strong className="text-slate-700">{activeProviderLabel}</strong>
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2.5">
                {!isPlaying ? (
                  <button
                    type="button"
                    disabled={isSynthesizing}
                    onClick={handlePlay}
                    className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#0F766E] px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-teal-800 disabled:opacity-70"
                  >
                    {isSynthesizing ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        <span>Synthesizing...</span>
                      </>
                    ) : (
                      <>
                        <Play className="h-4 w-4" aria-hidden="true" />
                        <span>Play for Patient</span>
                      </>
                    )}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={handlePause}
                    className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-amber-300 bg-amber-50 px-5 py-2.5 text-sm font-semibold text-[#D97706] transition hover:bg-amber-100"
                  >
                    <Pause className="h-4 w-4" aria-hidden="true" />
                    <span>Pause</span>
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => setShowEnglishSubtitle((prev) => !prev)}
                  className={`inline-flex cursor-pointer items-center gap-1.5 rounded-xl border px-3.5 py-2.5 text-xs font-semibold transition ${
                    showEnglishSubtitle
                      ? 'border-[#0F766E] bg-teal-50 text-[#0F766E]'
                      : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  <Subtitles className="h-4 w-4" aria-hidden="true" />
                  <span>English Subtitle: {showEnglishSubtitle ? 'On' : 'Off'}</span>
                </button>
              </div>
            </div>

            {ttsNotice && (
              <p className="mt-3 text-xs text-[#D97706]">{ttsNotice}</p>
            )}
          </div>

          {/* Patient Care Sharing Section */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="mb-3 flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <p className="text-sm font-semibold text-slate-900">
                  Patient Care Sharing (Clinician-Approved Only)
                </p>
                {consultation?.consent && (
                  <p className="text-xs text-slate-600">
                    Caregiver sharing:{' '}
                    <strong
                      className={
                        consultation.consent.caregiverSharingConsented
                          ? 'text-emerald-700'
                          : 'text-slate-700'
                      }
                    >
                      {consultation.consent.caregiverSharingConsented
                        ? 'Consented by patient'
                        : 'Not consented (patient-only)'}
                    </strong>
                  </p>
                )}
              </div>
              <span className="text-xs text-slate-600">
                {fileShareSupported
                  ? 'Audio-file sharing supported on this device (Web Share API)'
                  : 'Desktop fallback: audio-file sharing unsupported here — use Download Audio + WhatsApp text'}
              </span>
            </div>

            <div className="flex flex-wrap gap-2.5">
              <button
                type="button"
                disabled={!isApproved || isSharing}
                onClick={handleShareAudioAndSummary}
                className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isSharing ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Share2 className="h-4 w-4" aria-hidden="true" />
                )}
                <span>Share Audio + Summary</span>
              </button>

              <button
                type="button"
                disabled={!isApproved || isSharing}
                onClick={handleDownloadAudio}
                className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Download className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
                <span>Download Audio</span>
              </button>

              <button
                type="button"
                disabled={!isApproved}
                onClick={handleCopySummary}
                className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {copiedSummary ? (
                  <>
                    <Check className="h-4 w-4 text-emerald-600" aria-hidden="true" />
                    <span>Copied Summary</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-4 w-4 text-slate-600" aria-hidden="true" />
                    <span>Copy Patient Summary</span>
                  </>
                )}
              </button>
            </div>

            {shareNotice && (
              <p role="status" className="mt-3 text-xs text-slate-700">
                {shareNotice}
              </p>
            )}
          </div>
        </div>

        <div className="mt-6 flex flex-wrap gap-3 border-t border-slate-100 pt-5">
          <button
            type="button"
            onClick={() => {
              stopAllAudio();
              onBackToReview();
            }}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 transition hover:bg-slate-50"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            <span>Back to Review</span>
          </button>

          <button
            type="button"
            onClick={() => {
              stopAllAudio();
              onReturnToDashboard();
            }}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 transition hover:bg-slate-50"
          >
            <Home className="h-4 w-4" aria-hidden="true" />
            <span>Return to Dashboard</span>
          </button>
        </div>
      </section>
    </div>
  );
}
