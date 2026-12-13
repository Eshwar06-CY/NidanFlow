import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Bell,
  CheckCircle2,
  Download,
  FileText,
  Loader2,
  LogOut,
  Pause,
  Pill,
  Play,
  RefreshCw,
  ShieldCheck,
  Volume2,
  Wifi,
  WifiOff,
} from 'lucide-react';
import {
  clearPatientOfflineData,
  fetchPatientAudioBlob,
  getPatientToken,
  loginPatient,
  readAuthorizedOfflineSnapshot,
  registerPatient,
  syncPatientPortalData,
} from '../../services/patientPortalService';
import {
  getInstallMode,
  IOS_INSTALL_STEPS,
  isIosDevice,
  isStandaloneDisplay,
} from '../../utils/pwaInstall';

const CHANNEL_LABELS = {
  PWA_PUSH: 'App Notification',
  WHATSAPP: 'WhatsApp',
  SMS: 'SMS',
};

function formatSyncTime(iso) {
  if (!iso) return 'Not synced yet';
  try {
    return new Date(iso).toLocaleString('en-IN', {
      dateStyle: 'medium',
      timeStyle: 'short',
    });
  } catch {
    return iso;
  }
}

function PatientAudioPlayer({ consultationId, artifactId, isOnline, onAuthExpired }) {
  const audioRef = useRef(null);
  const objectUrlRef = useRef(null);
  const [objectUrl, setObjectUrl] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const revokeUrl = useCallback(() => {
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
    setObjectUrl('');
  }, []);

  useEffect(() => {
    return () => {
      revokeUrl();
    };
  }, [revokeUrl]);

  const handleTogglePlay = async () => {
    setErrorMsg('');
    if (objectUrl && audioRef.current) {
      if (isPlaying) {
        audioRef.current.pause();
      } else {
        try {
          await audioRef.current.play();
        } catch {
          setErrorMsg('Unable to start audio playback.');
        }
      }
      return;
    }

    if (!isOnline) {
      setErrorMsg('Connect to the internet to play your approved audio summary.');
      return;
    }

    setIsLoading(true);
    try {
      const { blob } = await fetchPatientAudioBlob({ consultationId, artifactId });
      revokeUrl();
      const nextUrl = URL.createObjectURL(blob);
      objectUrlRef.current = nextUrl;
      setObjectUrl(nextUrl);
      // Wait for <audio src> to mount and start playback
      setTimeout(async () => {
        if (audioRef.current) {
          try {
            await audioRef.current.play();
          } catch {
            setErrorMsg('Audio loaded — press play to listen.');
          }
        }
      }, 0);
    } catch (err) {
      if (err.status === 401 || err.status === 403) {
        onAuthExpired?.();
        return;
      }
      setErrorMsg(
        err.status === 404
          ? 'This audio summary is currently unavailable.'
          : err.message || 'Unable to load audio summary.'
      );
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="rounded-xl border border-teal-100 bg-[#FAF7F2] p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-semibold text-[#0F766E]">
          <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
          Regional-language audio summary
        </span>
        <button
          type="button"
          onClick={handleTogglePlay}
          disabled={isLoading}
          className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-[#0F766E] px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-teal-800 disabled:opacity-60"
        >
          {isLoading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
          ) : isPlaying ? (
            <Pause className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          <span>{isLoading ? 'Loading…' : isPlaying ? 'Pause' : 'Play Summary'}</span>
        </button>
      </div>
      {objectUrl && (
        <audio
          ref={audioRef}
          src={objectUrl}
          controls
          onPlay={() => setIsPlaying(true)}
          onPause={() => setIsPlaying(false)}
          onEnded={() => setIsPlaying(false)}
          onError={() => {
            setIsPlaying(false);
            setErrorMsg('Audio playback failed.');
          }}
          className="mt-2.5 h-8 w-full"
        />
      )}
      {errorMsg && (
        <p role="alert" className="mt-2 text-[11px] text-red-700">
          {errorMsg}
        </p>
      )}
    </div>
  );
}

export function PatientPortalPage() {
  const [mode, setMode] = useState('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [patientReference, setPatientReference] = useState('');
  const [activationToken, setActivationToken] = useState('');
  const [authError, setAuthError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const [snapshot, setSnapshot] = useState(() => readAuthorizedOfflineSnapshot());
  const [isAuthenticated, setIsAuthenticated] = useState(() => Boolean(getPatientToken()));
  const [isOnline, setIsOnline] = useState(() =>
    typeof navigator !== 'undefined' ? navigator.onLine : true
  );
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncError, setSyncError] = useState('');
  const [activeTab, setActiveTab] = useState('visits');
  const [installPrompt, setInstallPrompt] = useState(null);
  const [isInstalled, setIsInstalled] = useState(() => isStandaloneDisplay());
  const [isIos] = useState(() => isIosDevice());
  const [installNotice, setInstallNotice] = useState('');
  const [showInstallHelp, setShowInstallHelp] = useState(false);

  const installMode = getInstallMode({
    isInstalled,
    hasInstallPrompt: Boolean(installPrompt),
    isIos,
  });

  useEffect(() => {
    const onOnline = () => setIsOnline(true);
    const onOffline = () => setIsOnline(false);
    const onInstall = (e) => {
      e.preventDefault();
      setInstallPrompt(e);
      setInstallNotice('');
    };
    const onAppInstalled = () => {
      setIsInstalled(true);
      setInstallPrompt(null);
      setShowInstallHelp(false);
      setInstallNotice('NidanFlow Patient Care has been installed.');
    };
    const mediaQuery =
      typeof window !== 'undefined' && window.matchMedia
        ? window.matchMedia('(display-mode: standalone)')
        : null;
    const onDisplayChange = (e) => {
      if (e.matches) {
        setIsInstalled(true);
        setInstallPrompt(null);
      }
    };
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    window.addEventListener('beforeinstallprompt', onInstall);
    window.addEventListener('appinstalled', onAppInstalled);
    mediaQuery?.addEventListener?.('change', onDisplayChange);
    return () => {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
      window.removeEventListener('beforeinstallprompt', onInstall);
      window.removeEventListener('appinstalled', onAppInstalled);
      mediaQuery?.removeEventListener?.('change', onDisplayChange);
    };
  }, []);

  const handleSync = useCallback(async () => {
    if (!getPatientToken()) return;
    setIsSyncing(true);
    setSyncError('');
    try {
      const next = await syncPatientPortalData();
      setSnapshot(next);
      setIsAuthenticated(true);
    } catch (err) {
      if (err.status === 401 || err.status === 403) {
        setIsAuthenticated(false);
        setSnapshot(null);
        setAuthError('Your session expired or access was revoked. Please sign in again.');
      } else {
        setSyncError('Showing last saved copy — unable to reach server right now.');
      }
    } finally {
      setIsSyncing(false);
    }
  }, []);

  useEffect(() => {
    if (isAuthenticated && isOnline) {
      handleSync();
    }
  }, [isAuthenticated, isOnline, handleSync]);

  const handleAuthSubmit = async (e) => {
    e.preventDefault();
    setAuthError('');
    if (mode === 'register' && !activationToken.trim()) {
      setAuthError('Activation token is required.');
      return;
    }
    setIsSubmitting(true);
    try {
      if (mode === 'register') {
        await registerPatient({
          patientReference,
          activationToken,
          email,
          password,
        });
        setActivationToken('');
      } else {
        await loginPatient({ email, password });
      }
      setPassword('');
      setIsAuthenticated(true);
      await handleSync();
    } catch (err) {
      setAuthError(err.message || 'Authentication failed.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleLogout = () => {
    clearPatientOfflineData();
    setIsAuthenticated(false);
    setSnapshot(null);
    setEmail('');
    setPassword('');
    setActivationToken('');
    setAuthError('');
  };

  const handleInstall = async () => {
    setInstallNotice('');
    if (installPrompt) {
      try {
        installPrompt.prompt();
        const choice = await installPrompt.userChoice;
        if (choice?.outcome === 'accepted') {
          setIsInstalled(true);
          setShowInstallHelp(false);
          setInstallNotice('NidanFlow Patient Care is being installed.');
        } else {
          setInstallNotice('Installation dismissed. You can install NidanFlow anytime from here.');
        }
      } catch {
        setShowInstallHelp(true);
      } finally {
        setInstallPrompt(null);
      }
      return;
    }
    setShowInstallHelp((prev) => !prev);
  };

  const renderInstallPanel = (compact = false) => {
    if (installMode === 'installed') return null;
    return (
      <div
        className={`rounded-2xl border border-teal-200 bg-teal-50/70 ${
          compact ? 'p-3.5' : 'mt-5 p-4'
        } text-xs text-[#0F1E2E]`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div>
            <p className="font-semibold text-[#0F766E]">Install NidanFlow App</p>
            <p className="mt-0.5 text-[11px] text-[#4A5A6A]">
              {installMode === 'ios'
                ? 'Add to your iPhone or iPad Home Screen for quick access.'
                : 'Keep your approved care summaries available as an app.'}
            </p>
          </div>
          <button
            type="button"
            onClick={handleInstall}
            className={`inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-xl bg-[#0F766E] px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-teal-800 ${
              compact ? '' : 'w-full'
            }`}
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            <span>
              {installMode === 'ios' ? 'How to Install (iOS)' : 'Install NidanFlow App'}
            </span>
          </button>
        </div>
        {installNotice && (
          <p role="status" className="mt-2 text-[11px] font-medium text-[#0F766E]">
            {installNotice}
          </p>
        )}
        {showInstallHelp && (
          <div className="mt-3 rounded-xl border border-teal-200 bg-white p-3 text-[11px] leading-relaxed text-[#4A5A6A]">
            {installMode === 'ios' ? (
              <>
                <p className="font-semibold text-[#0F1E2E]">Install on iPhone or iPad (Safari):</p>
                <ol className="mt-1.5 list-decimal space-y-1 pl-4">
                  {IOS_INSTALL_STEPS.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
              </>
            ) : (
              <p>
                To install NidanFlow in Chrome or Edge, open your browser menu (⋮) and choose{' '}
                <strong className="text-[#0F1E2E]">Install NidanFlow Patient Care</strong> (or click
                the install icon in the address bar). Remote deployments require HTTPS.
              </p>
            )}
          </div>
        )}
      </div>
    );
  };

  if (!isAuthenticated && !snapshot) {
    return (
      <div className="min-h-screen bg-[#FAF7F2] px-4 py-10 text-[#0F1E2E]">
        <div className="mx-auto max-w-md rounded-2xl border border-[#E6DFD3] bg-white p-7 shadow-xs">
          <div className="mb-6">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-teal-200 bg-teal-50 px-3 py-1 text-xs font-medium text-[#0F766E]">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              Patient Care Portal
            </span>
            <h1 className="mt-3 font-serif text-3xl text-[#0F1E2E]" style={{ fontFamily: "'Instrument Serif', serif" }}>
              Your approved care, always within reach.
            </h1>
            <p className="mt-1.5 text-sm text-[#4A5A6A]">
              Sign in to view doctor-approved summaries, prescriptions, and medication reminders.
            </p>
          </div>

          <div className="mb-5 grid grid-cols-2 rounded-xl bg-[#FAF7F2] p-1 text-sm font-medium">
            <button
              type="button"
              onClick={() => {
                setMode('login');
                setActivationToken('');
                setAuthError('');
              }}
              className={`rounded-lg py-2 transition ${
                mode === 'login' ? 'bg-white text-[#0F766E] shadow-xs' : 'text-[#4A5A6A]'
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => {
                setMode('register');
                setAuthError('');
              }}
              className={`rounded-lg py-2 transition ${
                mode === 'register' ? 'bg-white text-[#0F766E] shadow-xs' : 'text-[#4A5A6A]'
              }`}
            >
              Activate Account
            </button>
          </div>

          {authError && (
            <div role="alert" className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
              {authError}
            </div>
          )}

          <form onSubmit={handleAuthSubmit} className="space-y-4">
            {mode === 'register' && (
              <>
                <div>
                  <label
                    htmlFor="patient-ref-input"
                    className="block text-xs font-semibold uppercase tracking-wide text-[#4A5A6A]"
                  >
                    Clinic Patient Reference
                  </label>
                  <input
                    id="patient-ref-input"
                    type="text"
                    required
                    value={patientReference}
                    onChange={(e) => setPatientReference(e.target.value)}
                    placeholder="e.g., PAT-2026-0001"
                    className="mt-1.5 w-full rounded-xl border border-[#D8D0C2] bg-[#FAF7F2]/50 px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="patient-activation-token-input"
                    className="block text-xs font-semibold uppercase tracking-wide text-[#4A5A6A]"
                  >
                    Activation Token
                  </label>
                  <input
                    id="patient-activation-token-input"
                    type="text"
                    required
                    autoComplete="off"
                    spellCheck={false}
                    value={activationToken}
                    onChange={(e) => setActivationToken(e.target.value)}
                    placeholder="One-time token provided by your clinic"
                    className="mt-1.5 w-full rounded-xl border border-[#D8D0C2] bg-[#FAF7F2]/50 px-3.5 py-2.5 font-mono text-xs focus:border-[#0F766E] focus:bg-white focus:outline-none"
                  />
                  <p className="mt-1 text-[11px] text-[#4A5A6A]">
                    Ask your clinic reception or doctor for a single-use activation token.
                  </p>
                </div>
              </>
            )}
            <div>
              <label
                htmlFor="patient-email-input"
                className="block text-xs font-semibold uppercase tracking-wide text-[#4A5A6A]"
              >
                Email Address
              </label>
              <input
                id="patient-email-input"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="mt-1.5 w-full rounded-xl border border-[#D8D0C2] bg-[#FAF7F2]/50 px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="patient-password-input"
                className="block text-xs font-semibold uppercase tracking-wide text-[#4A5A6A]"
              >
                Password
              </label>
              <input
                id="patient-password-input"
                type="password"
                required
                minLength={mode === 'register' ? 8 : 1}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="mt-1.5 w-full rounded-xl border border-[#D8D0C2] bg-[#FAF7F2]/50 px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full cursor-pointer rounded-xl bg-[#0F766E] py-3 text-sm font-semibold text-white transition hover:bg-teal-800 disabled:opacity-60"
            >
              {isSubmitting ? 'Please wait…' : mode === 'register' ? 'Activate & Continue' : 'Sign In'}
            </button>
          </form>
          {renderInstallPanel(false)}
        </div>
      </div>
    );
  }

  const profile = snapshot?.profile;
  const consultations = snapshot?.consultations || [];
  const reminders = snapshot?.reminders || [];

  return (
    <div className="min-h-screen bg-[#FAF7F2] text-[#0F1E2E]">
      <header className="border-b border-[#E6DFD3] bg-white/90 px-4 py-4 backdrop-blur">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="font-serif text-2xl text-[#0F1E2E]" style={{ fontFamily: "'Instrument Serif', serif" }}>
              NidanFlow Patient Care
            </h1>
            <p className="text-xs text-[#4A5A6A]">
              {profile ? `${profile.full_name} • ${profile.patient_reference}` : 'Offline saved view'}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-medium ${
                isOnline
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                  : 'border-amber-200 bg-amber-50 text-amber-800'
              }`}
            >
              {isOnline ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
              {isOnline ? 'Online' : 'Offline copy'}
            </span>
            {installMode !== 'installed' && (
              <button
                type="button"
                onClick={handleInstall}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-3 py-1.5 text-xs font-medium text-[#0F766E]"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                Install NidanFlow App
              </button>
            )}
            <button
              type="button"
              disabled={!isOnline || isSyncing || !isAuthenticated}
              onClick={handleSync}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#D8D0C2] bg-white px-3 py-1.5 text-xs font-medium text-[#0F1E2E] disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isSyncing ? 'animate-spin' : ''}`} />
              Sync
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#D8D0C2] bg-white px-3 py-1.5 text-xs font-medium text-[#4A5A6A] hover:text-red-700"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign Out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl space-y-5 px-4 py-6">
        {renderInstallPanel(true)}
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#4A5A6A]">
          <span>Last synced: {formatSyncTime(snapshot?.syncedAt)}</span>
          {syncError && <span className="text-amber-700">{syncError}</span>}
        </div>

        <div className="grid grid-cols-2 gap-2 rounded-xl border border-[#E6DFD3] bg-white p-1">
          <button
            type="button"
            onClick={() => setActiveTab('visits')}
            className={`inline-flex cursor-pointer items-center justify-center gap-2 rounded-lg py-2.5 text-sm font-semibold transition ${
              activeTab === 'visits' ? 'bg-[#0F766E] text-white' : 'text-[#4A5A6A] hover:bg-[#FAF7F2]'
            }`}
          >
            <FileText className="h-4 w-4" />
            Approved Visits ({consultations.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('reminders')}
            className={`inline-flex cursor-pointer items-center justify-center gap-2 rounded-lg py-2.5 text-sm font-semibold transition ${
              activeTab === 'reminders' ? 'bg-[#0F766E] text-white' : 'text-[#4A5A6A] hover:bg-[#FAF7F2]'
            }`}
          >
            <Bell className="h-4 w-4" />
            Reminders ({reminders.length})
          </button>
        </div>

        {activeTab === 'visits' && (
          <div className="space-y-4">
            {consultations.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-[#D8D0C2] bg-white p-8 text-center text-sm text-[#4A5A6A]">
                No doctor-approved consultations are available yet. Records appear here only after
                your clinician reviews and approves them.
              </div>
            ) : (
              consultations.map((c) => {
                const localized = c.patient_summary?.localized_text || '';
                const english = c.patient_summary?.english_text || '';
                return (
                  <article
                    key={c.consultation_id}
                    className="space-y-4 rounded-2xl border border-[#E6DFD3] bg-white p-5 shadow-xs"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[#F0EAE0] pb-3">
                      <div>
                        <h2 className="text-base font-semibold text-[#0F1E2E]">
                          {c.chief_complaint || 'Clinic Consultation'}
                        </h2>
                        <p className="text-xs text-[#4A5A6A]">
                          {c.clinic_name} • Approved {formatSyncTime(c.approved_at)} • v{c.version_number}
                        </p>
                      </div>
                      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                        <CheckCircle2 className="h-3 w-3" />
                        Doctor Approved
                      </span>
                    </div>

                    {localized && (
                      <div className="rounded-xl border border-teal-100 bg-teal-50/50 p-3.5 text-sm text-[#0F1E2E]">
                        <p className="text-[11px] font-semibold uppercase tracking-wide text-[#0F766E]">
                          Your Summary ({c.patient_summary?.language || 'preferred'})
                        </p>
                        <p className="mt-1 leading-relaxed">{localized}</p>
                        {english && english !== localized && (
                          <p className="mt-2 border-t border-teal-100 pt-2 text-xs text-[#4A5A6A]">
                            English reference: {english}
                          </p>
                        )}
                      </div>
                    )}

                    {c.prescriptions?.length > 0 && (
                      <div>
                        <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-[#4A5A6A]">
                          <Pill className="h-3.5 w-3.5 text-[#0F766E]" />
                          Prescribed Medicines
                        </h3>
                        <div className="space-y-2">
                          {c.prescriptions.map((rx, idx) => (
                            <div
                              key={`${c.consultation_id}-rx-${idx}`}
                              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#ECE6DA] bg-[#FAF7F2] px-3.5 py-2.5 text-sm"
                            >
                              <span className="font-semibold text-[#0F1E2E]">{rx.medicine_name}</span>
                              <span className="text-xs text-[#4A5A6A]">
                                {[rx.dosage, rx.frequency, rx.duration].filter(Boolean).join(' • ') ||
                                  'Confirm details with clinic'}
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {(c.follow_up || c.lifestyle_advice) && (
                      <div className="grid gap-3 sm:grid-cols-2">
                        {c.follow_up && (
                          <div className="rounded-xl border border-[#ECE6DA] bg-[#FAF7F2] p-3 text-xs">
                            <p className="font-semibold text-[#0F1E2E]">Follow-up</p>
                            <p className="mt-1 text-[#4A5A6A]">{c.follow_up}</p>
                          </div>
                        )}
                        {c.lifestyle_advice && (
                          <div className="rounded-xl border border-[#ECE6DA] bg-[#FAF7F2] p-3 text-xs">
                            <p className="font-semibold text-[#0F1E2E]">Care Advice</p>
                            <p className="mt-1 text-[#4A5A6A]">{c.lifestyle_advice}</p>
                          </div>
                        )}
                      </div>
                    )}

                    {c.audio_available && c.artifact_id && (
                      <PatientAudioPlayer
                        consultationId={c.consultation_id}
                        artifactId={c.artifact_id}
                        isOnline={isOnline}
                        onAuthExpired={() => {
                          setIsAuthenticated(false);
                          setSnapshot(null);
                          setAuthError('Your session expired or access was revoked. Please sign in again.');
                        }}
                      />
                    )}
                  </article>
                );
              })
            )}
          </div>
        )}

        {activeTab === 'reminders' && (
          <div className="space-y-3">
            {reminders.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-[#D8D0C2] bg-white p-8 text-center text-sm text-[#4A5A6A]">
                No medication or follow-up reminders scheduled yet.
              </div>
            ) : (
              reminders.map((r) => (
                <div
                  key={r.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E6DFD3] bg-white p-4 shadow-xs"
                >
                  <div>
                    <p className="text-sm font-semibold text-[#0F1E2E]">{r.title}</p>
                    <p className="text-xs text-[#4A5A6A]">
                      {r.schedule_text} • {r.timezone}
                    </p>
                    <p className="mt-1 text-[11px] text-[#4A5A6A]">
                      Channel: {CHANNEL_LABELS[r.channel] || r.channel}
                      {r.channel !== 'PWA_PUSH' && !r.provider_configured
                        ? ' (External provider not configured)'
                        : ''}
                    </p>
                  </div>
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                      r.status === 'CANCELLED'
                        ? 'border-slate-200 bg-slate-50 text-slate-600'
                        : r.status === 'PENDING_PROVIDER'
                        ? 'border-amber-200 bg-amber-50 text-amber-800'
                        : 'border-teal-200 bg-teal-50 text-[#0F766E]'
                    }`}
                  >
                    {r.status}
                  </span>
                </div>
              ))
            )}
          </div>
        )}
      </main>
    </div>
  );
}
