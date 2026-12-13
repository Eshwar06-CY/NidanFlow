import { useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Copy,
  KeyRound,
  Loader2,
  RefreshCw,
  Search,
  UserPlus,
} from 'lucide-react';
import {
  createTenantConsultation,
  getTenantConsultationBundle,
  issuePatientActivationToken,
  registerClinicPatient,
  searchClinicPatients,
} from '../../services/tenantClinicalService';

const LANGUAGE_OPTIONS = [
  { value: 'kn', label: 'Kannada' },
  { value: 'hi', label: 'Hindi' },
  { value: 'en', label: 'Indian English' },
];

export function PatientRegistryPanel({
  clinicId,
  clinicName,
  selectedPatient,
  onSelectPatient,
  onConsultationCreated,
  onConsultationRecovered,
  disabled = false,
}) {
  const [query, setQuery] = useState('');
  const [patients, setPatients] = useState([]);
  const [total, setTotal] = useState(0);
  const [isSearching, setIsSearching] = useState(false);
  const [searchError, setSearchError] = useState('');

  const [showRegister, setShowRegister] = useState(false);
  const [regForm, setRegForm] = useState({
    fullName: '',
    preferredLanguage: 'kn',
    phone: '',
  });
  const [regErrors, setRegErrors] = useState({});
  const [regSubmitError, setRegSubmitError] = useState('');
  const [isRegistering, setIsRegistering] = useState(false);

  const [isCreatingConsultation, setIsCreatingConsultation] = useState(false);
  const [consultationError, setConsultationError] = useState('');

  const [recoverId, setRecoverId] = useState('');
  const [isRecovering, setIsRecovering] = useState(false);
  const [recoverError, setRecoverError] = useState('');

  // Ephemeral in-memory state only (never written to localStorage/sessionStorage/logs)
  const [activationResult, setActivationResult] = useState(null);
  const [isIssuingToken, setIsIssuingToken] = useState(false);
  const [tokenError, setTokenError] = useState('');
  const [tokenCopied, setTokenCopied] = useState(false);

  useEffect(() => {
    setActivationResult(null);
    setTokenError('');
    setTokenCopied(false);
  }, [selectedPatient?.patient_id, clinicId]);

  const handleIssueActivationToken = async () => {
    if (!selectedPatient || !clinicId || isIssuingToken || disabled) return;
    setIsIssuingToken(true);
    setTokenError('');
    setTokenCopied(false);
    try {
      const issued = await issuePatientActivationToken({
        clinicId,
        patientId: selectedPatient.patient_id,
        ttlHours: 72,
      });
      setActivationResult(issued);
    } catch (err) {
      setActivationResult(null);
      setTokenError(err.message || 'Unable to issue activation token.');
    } finally {
      setIsIssuingToken(false);
    }
  };

  const handleCopyActivationToken = async () => {
    if (!activationResult?.activation_token) return;
    try {
      await navigator.clipboard.writeText(activationResult.activation_token);
      setTokenCopied(true);
    } catch {
      setTokenError('Unable to copy automatically. Select and copy the token manually.');
    }
  };

  const runSearch = async (searchTerm = query) => {
    if (!clinicId || disabled) return;
    setIsSearching(true);
    setSearchError('');
    try {
      const resp = await searchClinicPatients({
        clinicId,
        query: searchTerm,
        limit: 15,
        offset: 0,
      });
      setPatients(resp.items || []);
      setTotal(resp.total ?? (resp.items?.length || 0));
    } catch (err) {
      setPatients([]);
      setTotal(0);
      setSearchError(err.message || 'Unable to load clinic patients.');
    } finally {
      setIsSearching(false);
    }
  };

  useEffect(() => {
    if (clinicId && !disabled) {
      runSearch('');
    } else {
      setPatients([]);
      setTotal(0);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clinicId, disabled]);

  const handleRegisterSubmit = async (e) => {
    e.preventDefault();
    if (isRegistering) return;
    setRegSubmitError('');
    const nextErrors = {};
    if (!regForm.fullName.trim()) {
      nextErrors.fullName = 'Patient full name is required.';
    }
    if (!regForm.preferredLanguage.trim()) {
      nextErrors.preferredLanguage = 'Preferred language is required.';
    }
    setRegErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;

    setIsRegistering(true);
    try {
      const created = await registerClinicPatient({
        clinicId,
        fullName: regForm.fullName,
        preferredLanguage: regForm.preferredLanguage,
        phone: regForm.phone,
      });
      onSelectPatient(created);
      setRegForm({ fullName: '', preferredLanguage: 'kn', phone: '' });
      setShowRegister(false);
      await runSearch(created.full_name);
    } catch (err) {
      setRegSubmitError(err.message || 'Unable to register patient.');
    } finally {
      setIsRegistering(false);
    }
  };

  const handleCreateConsultation = async () => {
    if (!selectedPatient || isCreatingConsultation || disabled) return;
    setIsCreatingConsultation(true);
    setConsultationError('');
    try {
      const consultation = await createTenantConsultation({
        clinicId,
        patientId: selectedPatient.patient_id,
        consultationType: 'OPD',
      });
      onConsultationCreated(consultation, selectedPatient);
    } catch (err) {
      setConsultationError(err.message || 'Unable to create consultation.');
    } finally {
      setIsCreatingConsultation(false);
    }
  };

  const handleRecoverSubmit = async (e) => {
    e.preventDefault();
    const trimmed = recoverId.trim();
    if (!trimmed || isRecovering || disabled) return;
    setIsRecovering(true);
    setRecoverError('');
    try {
      const bundle = await getTenantConsultationBundle({
        clinicId,
        consultationId: trimmed,
      });
      onConsultationRecovered(bundle);
      setRecoverId('');
    } catch (err) {
      setRecoverError(err.message || 'Consultation could not be loaded for this clinic.');
    } finally {
      setIsRecovering(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Patient Search & Selection */}
      <section
        aria-labelledby="patient-registry-heading"
        className="border border-[#E4DDD0] bg-white p-6 lg:col-span-7"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E4DDD0] pb-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#0F766E]">
              Clinic Patient Registry
            </p>
            <h2
              id="patient-registry-heading"
              className="font-editorial mt-1 text-2xl text-[#0F1E2E]"
            >
              Select or register a patient
            </h2>
          </div>
          <button
            type="button"
            disabled={disabled}
            onClick={() => {
              setShowRegister((prev) => !prev);
              setRegSubmitError('');
            }}
            className="inline-flex cursor-pointer items-center gap-1.5 border border-[#0F766E] bg-[#E6EFEA] px-3.5 py-2 text-xs font-semibold text-[#0F766E] transition-colors hover:bg-[#0F766E] hover:text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{showRegister ? 'Close Registration' : 'Register Walk-In Patient'}</span>
          </button>
        </div>

        {showRegister && (
          <form
            onSubmit={handleRegisterSubmit}
            noValidate
            className="mt-4 space-y-3 border border-[#E4DDD0] bg-[#FAF7F2] p-4"
          >
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#0F1E2E]">
              New Walk-In Patient ({clinicName || 'Active Clinic'})
            </h3>
            {regSubmitError && (
              <div
                role="alert"
                className="flex items-start gap-2 border border-red-200 bg-red-50 p-2.5 text-xs text-red-800"
              >
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{regSubmitError}</span>
              </div>
            )}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="walkin-full-name"
                  className="block text-[11px] font-semibold uppercase tracking-wider text-[#4A5A6A]"
                >
                  Full Name *
                </label>
                <input
                  id="walkin-full-name"
                  type="text"
                  value={regForm.fullName}
                  onChange={(e) => setRegForm({ ...regForm, fullName: e.target.value })}
                  placeholder="Patient full name"
                  className="mt-1 w-full border border-[#E4DDD0] bg-white px-3 py-2 text-sm focus:border-[#0F766E] focus:outline-none"
                />
                {regErrors.fullName && (
                  <p role="alert" className="mt-1 text-xs text-red-700">
                    {regErrors.fullName}
                  </p>
                )}
              </div>
              <div>
                <label
                  htmlFor="walkin-language"
                  className="block text-[11px] font-semibold uppercase tracking-wider text-[#4A5A6A]"
                >
                  Preferred Language *
                </label>
                <select
                  id="walkin-language"
                  value={regForm.preferredLanguage}
                  onChange={(e) => setRegForm({ ...regForm, preferredLanguage: e.target.value })}
                  className="mt-1 w-full border border-[#E4DDD0] bg-white px-3 py-2 text-sm focus:border-[#0F766E] focus:outline-none"
                >
                  {LANGUAGE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                {regErrors.preferredLanguage && (
                  <p role="alert" className="mt-1 text-xs text-red-700">
                    {regErrors.preferredLanguage}
                  </p>
                )}
              </div>
            </div>
            <div>
              <label
                htmlFor="walkin-phone"
                className="block text-[11px] font-semibold uppercase tracking-wider text-[#4A5A6A]"
              >
                Phone (Optional)
              </label>
              <input
                id="walkin-phone"
                type="tel"
                value={regForm.phone}
                onChange={(e) => setRegForm({ ...regForm, phone: e.target.value })}
                placeholder="+91..."
                className="mt-1 w-full border border-[#E4DDD0] bg-white px-3 py-2 text-sm focus:border-[#0F766E] focus:outline-none"
              />
            </div>
            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setShowRegister(false)}
                className="cursor-pointer border border-[#E4DDD0] bg-white px-3.5 py-2 text-xs font-medium text-[#0F1E2E]"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={isRegistering}
                className="inline-flex cursor-pointer items-center gap-1.5 bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0D5E58] disabled:opacity-60"
              >
                {isRegistering && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                <span>{isRegistering ? 'Registering…' : 'Register & Select'}</span>
              </button>
            </div>
          </form>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            runSearch(query);
          }}
          className="mt-4 flex gap-2"
        >
          <div className="relative flex-1">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#4A5A6A]"
              aria-hidden="true"
            />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search by name, patient reference, or phone"
              aria-label="Search clinic patients"
              className="w-full border border-[#E4DDD0] bg-[#FAF7F2] py-2 pl-9 pr-3 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={isSearching || disabled}
            className="inline-flex cursor-pointer items-center gap-1.5 border border-[#E4DDD0] bg-white px-4 py-2 text-xs font-semibold text-[#0F1E2E] hover:border-[#0F766E] disabled:opacity-60"
          >
            {isSearching ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>Search</span>
          </button>
        </form>

        {searchError && (
          <div
            role="alert"
            className="mt-3 flex items-start gap-2 border border-red-200 bg-red-50 p-3 text-xs text-red-800"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{searchError}</span>
          </div>
        )}

        <div className="mt-4">
          {isSearching ? (
            <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-6 text-center text-xs text-[#4A5A6A]">
              Loading clinic patients…
            </div>
          ) : patients.length === 0 ? (
            <div className="border border-dashed border-[#E4DDD0] bg-[#FAF7F2] p-6 text-center text-xs text-[#4A5A6A]">
              No matching patients found in this clinic. Register a walk-in patient to begin.
            </div>
          ) : (
            <div className="divide-y divide-[#E4DDD0] border border-[#E4DDD0]">
              {patients.map((pat) => {
                const isSelected = selectedPatient?.patient_id === pat.patient_id;
                return (
                  <button
                    key={pat.patient_id}
                    type="button"
                    onClick={() => onSelectPatient(pat)}
                    className={`flex w-full cursor-pointer items-center justify-between gap-3 px-4 py-3 text-left transition-colors ${
                      isSelected ? 'bg-[#E6EFEA]' : 'bg-white hover:bg-[#FAF7F2]'
                    }`}
                  >
                    <div>
                      <p className="text-sm font-semibold text-[#0F1E2E]">{pat.full_name}</p>
                      <p className="mt-0.5 text-xs text-[#4A5A6A]">
                        {pat.clinic_patient_number} · Lang: {pat.preferred_language}
                        {pat.primary_phone ? ` · ${pat.primary_phone}` : ''}
                      </p>
                    </div>
                    {isSelected ? (
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#0F766E]">
                        <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                        Selected
                      </span>
                    ) : (
                      <span className="text-xs font-medium text-[#0F766E]">Select</span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
          <p className="mt-2 text-[11px] text-[#4A5A6A]">
            Showing {patients.length} of {total} clinic-scoped patient record(s).
          </p>
        </div>
      </section>

      {/* Consultation Creation & Recovery by ID */}
      <section className="space-y-6 lg:col-span-5">
        <div className="border border-[#E4DDD0] bg-white p-6">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#0F766E]">
            Start Live Consultation
          </p>
          <h3 className="font-editorial mt-1 text-2xl text-[#0F1E2E]">
            Create server-issued visit
          </h3>
          {selectedPatient ? (
            <div className="mt-4 space-y-3">
              <div className="border border-[#0F766E]/30 bg-[#E6EFEA]/60 p-3.5 text-xs text-[#0F1E2E]">
                <p className="font-semibold">{selectedPatient.full_name}</p>
                <p className="mt-0.5 text-[#4A5A6A]">
                  {selectedPatient.clinic_patient_number} · Ref: {selectedPatient.patient_reference}
                </p>
              </div>
              <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-[#0F1E2E]">Patient Portal Activation</span>
                  <button
                    type="button"
                    disabled={isIssuingToken || disabled}
                    onClick={handleIssueActivationToken}
                    className="inline-flex cursor-pointer items-center gap-1.5 border border-[#0F766E] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#0F766E] hover:bg-[#0F766E] hover:text-white disabled:opacity-50"
                  >
                    {isIssuingToken ? (
                      <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                    ) : (
                      <KeyRound className="h-3 w-3" aria-hidden="true" />
                    )}
                    <span>{activationResult ? 'Reissue Token' : 'Issue Activation Token'}</span>
                  </button>
                </div>
                {tokenError && (
                  <p role="alert" className="mt-2 text-[11px] text-red-700">
                    {tokenError}
                  </p>
                )}
                {activationResult && (
                  <div className="mt-2.5 space-y-2 border border-[#0F766E]/30 bg-white p-2.5">
                    <p className="text-[11px] text-[#4A5A6A]">
                      Shown once only — share securely with the patient. Expires:{' '}
                      {new Date(activationResult.expires_at).toLocaleString('en-IN')}
                    </p>
                    <div className="flex items-center gap-2">
                      <code className="flex-1 overflow-x-auto bg-[#FAF7F2] px-2 py-1.5 font-mono text-[11px] text-[#0F1E2E] select-all">
                        {activationResult.activation_token}
                      </code>
                      <button
                        type="button"
                        onClick={handleCopyActivationToken}
                        className="inline-flex shrink-0 cursor-pointer items-center gap-1 border border-[#E4DDD0] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#0F1E2E] hover:border-[#0F766E]"
                      >
                        <Copy className="h-3 w-3" aria-hidden="true" />
                        <span>{tokenCopied ? 'Copied' : 'Copy'}</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <p className="mt-3 text-xs leading-relaxed text-[#4A5A6A]">
              Select an existing patient or register a walk-in patient on the left to issue a new
              persistent consultation record.
            </p>
          )}
          {consultationError && (
            <div
              role="alert"
              className="mt-3 border border-red-200 bg-red-50 p-2.5 text-xs text-red-800"
            >
              {consultationError}
            </div>
          )}
          <button
            type="button"
            disabled={!selectedPatient || isCreatingConsultation || disabled}
            onClick={handleCreateConsultation}
            className="mt-4 inline-flex w-full cursor-pointer items-center justify-center gap-2 bg-[#0F766E] px-4 py-3 text-sm font-semibold text-white transition-colors hover:bg-[#0D5E58] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isCreatingConsultation && (
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            )}
            <span>
              {isCreatingConsultation
                ? 'Creating Consultation…'
                : 'Create Consultation & Capture Consent'}
            </span>
          </button>
        </div>

        <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-6">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#5F7A6E]">
            Consultation Recovery
          </p>
          <p className="mt-1.5 text-xs leading-relaxed text-[#4A5A6A]">
            Load an existing clinic consultation by its server-issued UUID. A clinic-wide persistent
            consultation listing endpoint is pending backend cutover.
          </p>
          <form onSubmit={handleRecoverSubmit} className="mt-3 flex gap-2">
            <input
              type="text"
              value={recoverId}
              onChange={(e) => setRecoverId(e.target.value)}
              placeholder="Consultation UUID"
              aria-label="Consultation UUID"
              className="flex-1 border border-[#E4DDD0] bg-white px-3 py-2 text-xs focus:border-[#0F766E] focus:outline-none"
            />
            <button
              type="submit"
              disabled={!recoverId.trim() || isRecovering || disabled}
              className="inline-flex cursor-pointer items-center gap-1 border border-[#E4DDD0] bg-white px-3 py-2 text-xs font-semibold text-[#0F1E2E] hover:border-[#0F766E] disabled:opacity-50"
            >
              {isRecovering && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
              <span>Load</span>
            </button>
          </form>
          {recoverError && (
            <p role="alert" className="mt-2 text-xs text-red-700">
              {recoverError}
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
