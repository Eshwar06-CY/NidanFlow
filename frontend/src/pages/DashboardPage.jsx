import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft } from 'lucide-react';
import { AppHeader } from '../components/AppHeader';
import { ConsultationDashboard } from '../components/ConsultationDashboard';
import { RecordingPanel } from '../components/RecordingPanel';
import { ClinicalNoteCard } from '../components/ClinicalNoteCard';
import { PatientSummaryCard } from '../components/PatientSummaryCard';
import { AudioPlayer } from '../components/AudioPlayer';
import { ConsentModal, CONSENT_VERSION } from '../components/ConsentModal';
import { SpeakerMappingPanel } from '../components/SpeakerMappingPanel';
import { VoiceCorrectionPanel } from '../components/VoiceCorrectionPanel';
import { DEMO_SCENARIOS, createLiveConsultationDraft } from '../data/demoScenarios';
import { checkBackendHealth, fetchProviderStatus } from '../services/healthService';
import {
  approveConsultation,
  extractClinicalNote,
  getConsultationTranscriptionStatus,
  recordConsultationConsent,
  saveSpeakerRoleMapping,
  submitConsultationTranscription,
} from '../services/consultationService';

function cloneScenario(scenario, selectedLanguage) {
  return {
    ...scenario,
    processingMode: 'demo',
    sourceEvidence: [],
    language:
      selectedLanguage && selectedLanguage !== 'auto'
        ? selectedLanguage
        : scenario.language,
    clinicalNote: {
      ...scenario.clinicalNote,
      vitals: { ...scenario.clinicalNote.vitals },
      prescription: scenario.clinicalNote.prescription.map((row) => ({ ...row })),
    },
    patientSummary: {
      ...scenario.patientSummary,
    },
  };
}

function formatSegmentTimestamp(seconds) {
  const safe = Math.max(0, Math.floor(Number(seconds) || 0));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function mapTranscriptionSegments(sttResult, roleAttributedSegments = []) {
  const sourceSegs =
    Array.isArray(roleAttributedSegments) && roleAttributedSegments.length > 0
      ? roleAttributedSegments
      : sttResult?.segments;

  if (Array.isArray(sourceSegs) && sourceSegs.length > 0) {
    return sourceSegs.map((seg, idx) => ({
      id: seg.segment_id || `seg-${idx + 1}`,
      time: `${formatSegmentTimestamp(seg.start_time)} - ${formatSegmentTimestamp(seg.end_time)}`,
      speaker: seg.speaker_id || 'Consultation',
      assignedRole: seg.assigned_role || null,
      attributionStatus: seg.attribution_status || null,
      text: seg.text || '',
      translation: idx === 0 ? sttResult?.english_transcript || '' : '',
    }));
  }
  if (sttResult?.transcript) {
    return [
      {
        id: 'seg-1',
        time: '00:00',
        speaker: 'Consultation',
        assignedRole: null,
        attributionStatus: null,
        text: sttResult.transcript,
        translation: sttResult.english_transcript || '',
      },
    ];
  }
  return [];
}

function mapLiveResponseToConsultation(apiResult, currentDraft, sttOverride = null) {
  const rxRows = (apiResult.prescription || []).map((item, idx) => ({
    id: `rx-live-${idx}-${Date.now()}`,
    medicine: item.medicine_name || '',
    dosage: item.dosage || '',
    frequency: item.frequency || '',
    duration: item.duration || '',
    uncertain: item.validation_status !== 'VERIFIED',
    provenance: item.provenance || null,
  }));

  const transcript = sttOverride
    ? mapTranscriptionSegments(sttOverride, apiResult.role_attributed_segments || [])
    : [
        {
          id: 1,
          time: '00:00',
          speaker: 'Consultation',
          text: apiResult.transcript || '',
          translation: apiResult.english_transcript || '',
        },
      ];

  return {
    ...currentDraft,
    id: apiResult.consultation_id || currentDraft.id,
    processingMode: apiResult.processing_mode || 'live',
    language: apiResult.patient_summary?.language || sttOverride?.detected_language || currentDraft.language,
    noiseWarning: apiResult.clarification_required
      ? 'One or more extracted fields require clinician verification before approval.'
      : null,
    hasDiarizedSpeakers: Boolean(sttOverride?.diarization_available),
    limitationNote: sttOverride?.limitation_note || '',
    speakerMappingConfirmed: Boolean(apiResult.speaker_mapping_confirmed),
    historicalMedications: apiResult.historical_medications || [],
    caregiverContext: apiResult.caregiver_context || [],
    unassignedClinicalFlags: apiResult.unassigned_clinical_flags || [],
    transcript,
    sourceEvidence: apiResult.source_evidence || [],
    clinicalNote: {
      chiefComplaint: apiResult.clinical_note?.chief_complaint || '',
      symptomDuration: apiResult.clinical_note?.symptom_duration || '',
      vitals: {
        bp: apiResult.clinical_note?.vitals?.bp || '',
        pulse: apiResult.clinical_note?.vitals?.pulse || '',
        temperature: apiResult.clinical_note?.vitals?.temperature || '',
        doctorMeasured: apiResult.clinical_note?.vitals?.doctor_measured || [],
        patientReported: apiResult.clinical_note?.vitals?.patient_reported || [],
        caregiverReported: apiResult.clinical_note?.vitals?.caregiver_reported || [],
        unknownSource: apiResult.clinical_note?.vitals?.unknown_source || [],
      },
      assessment: apiResult.clinical_note?.clinical_assessment || '',
      prescription: rxRows,
    },
    patientSummary: {
      language: apiResult.patient_summary?.language || currentDraft.language,
      localizedText: apiResult.patient_summary?.localized_text || '',
      englishText: apiResult.patient_summary?.english_text || '',
    },
  };
}

function getUnresolvedIssues(consultation) {
  if (!consultation) return [];
  const issues = [];
  const rows = consultation.clinicalNote?.prescription || [];

  rows.forEach((row, idx) => {
    const label = row.medicine.trim() || `Medication #${idx + 1}`;
    if (!row.medicine.trim()) {
      issues.push(`Medication #${idx + 1}: Medicine name is missing.`);
    }
    if (!row.dosage.trim()) {
      issues.push(`${label}: Dosage is missing.`);
    }
    if (!row.frequency.trim()) {
      issues.push(`${label}: Frequency is missing.`);
    }
    if (!row.duration.trim() || row.uncertain) {
      issues.push(`${label}: Duration is incomplete or marked uncertain.`);
    }
  });

  return issues;
}

export function DashboardPage() {
  const [consultationState, setConsultationState] = useState('IDLE');
  const [selectedLanguage, setSelectedLanguage] = useState('auto');
  const [activeConsultation, setActiveConsultation] = useState(null);
  const [lastActiveStage, setLastActiveStage] = useState('REVIEW');
  const [isApproved, setIsApproved] = useState(false);
  const [recentConsultations, setRecentConsultations] = useState([]);
  const [apiHealth, setApiHealth] = useState(null);
  const [providerStatus, setProviderStatus] = useState(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [processingStatusText, setProcessingStatusText] = useState('');
  const [processingError, setProcessingError] = useState('');
  const [pendingConsentDraft, setPendingConsentDraft] = useState(null);
  const [isRecordingConsent, setIsRecordingConsent] = useState(false);
  const [consentError, setConsentError] = useState('');
  const [dashboardNotice, setDashboardNotice] = useState('');

  useEffect(() => {
    let active = true;
    checkBackendHealth()
      .then((data) => {
        if (active) setApiHealth(data);
      })
      .catch(() => {
        if (active) setApiHealth(null);
      });

    fetchProviderStatus()
      .then((data) => {
        if (active) setProviderStatus(data);
      })
      .catch(() => {
        if (active) setProviderStatus(null);
      });

    return () => {
      active = false;
    };
  }, []);

  const unresolvedIssues = useMemo(
    () => getUnresolvedIssues(activeConsultation),
    [activeConsultation]
  );

  const handleStartLiveConsultation = () => {
    const draft = createLiveConsultationDraft(selectedLanguage);
    setPendingConsentDraft(draft);
    setConsentError('');
    setDashboardNotice('');
  };

  const handleAcceptConsent = async ({ caregiverSharingAccepted }) => {
    if (!pendingConsentDraft) return;
    setIsRecordingConsent(true);
    setConsentError('');

    let consentRecord = {
      recordingConsented: true,
      caregiverSharingConsented: Boolean(caregiverSharingAccepted),
      consentVersion: CONSENT_VERSION,
      recordedAt: new Date().toISOString(),
      consentToken: '',
    };

    if (apiHealth?.status === 'ok') {
      try {
        const res = await recordConsultationConsent({
          consultationId: pendingConsentDraft.id,
          recordingAccepted: true,
          caregiverSharingAccepted,
          consentVersion: CONSENT_VERSION,
        });
        consentRecord = {
          recordingConsented: res.recording_consented,
          caregiverSharingConsented: res.caregiver_sharing_consented,
          consentVersion: res.consent_version,
          recordedAt: res.recorded_at,
          consentToken: res.consent_token,
        };
      } catch (err) {
        setConsentError(err.message);
        setIsRecordingConsent(false);
        return;
      }
    }

    setActiveConsultation({
      ...pendingConsentDraft,
      consent: consentRecord,
    });
    setPendingConsentDraft(null);
    setIsRecordingConsent(false);
    setIsApproved(false);
    setProcessingError('');
    setLastActiveStage('LISTENING');
    setConsultationState('LISTENING');
  };

  const handleDeclineConsent = async () => {
    if (!pendingConsentDraft) return;
    if (apiHealth?.status === 'ok') {
      try {
        await recordConsultationConsent({
          consultationId: pendingConsentDraft.id,
          recordingAccepted: false,
          caregiverSharingAccepted: false,
          consentVersion: CONSENT_VERSION,
        });
      } catch {
        // Non-fatal if backend decline logging fails; still block mic
      }
    }
    setPendingConsentDraft(null);
    setConsentError('');
    setDashboardNotice(
      'Patient declined consultation recording consent. Microphone access and audio capture remain disabled.'
    );
  };

  const handleCancelConsent = () => {
    setPendingConsentDraft(null);
    setConsentError('');
  };

  const handleLaunchDemo = (scenario) => {
    const draft = cloneScenario(scenario, selectedLanguage);
    setActiveConsultation(draft);
    setIsApproved(false);
    setProcessingError('');
    setLastActiveStage('LISTENING');
    setConsultationState('LISTENING');
  };

  const handleEndAndReview = async ({
    audioBlob,
    durationSeconds,
    liveTranscriptSegments = [],
  } = {}) => {
    if (
      activeConsultation?.isLive &&
      providerStatus?.live_mode_ready &&
      audioBlob &&
      audioBlob.size > 0
    ) {
      setIsProcessing(true);
      setProcessingError('');
      setProcessingStatusText('Uploading audio for transcription...');
      try {
        const submitResp = await submitConsultationTranscription({
          audioBlob,
          language: selectedLanguage,
          durationSeconds,
          consultationId: activeConsultation.id,
          consentToken: activeConsultation.consent?.consentToken,
        });

        let sttResult = submitResp.result;
        if (submitResp.routing_mode === 'batch' && submitResp.status === 'processing') {
          setProcessingStatusText('Transcribing multi-minute audio with speaker diarization...');
          const maxAttempts = 120;
          for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
            await new Promise((resolve) => setTimeout(resolve, 2500));
            const statusResp = await getConsultationTranscriptionStatus({
              jobId: submitResp.job_id,
              consultationId: activeConsultation.id,
              consentToken: activeConsultation.consent?.consentToken,
            });
            if (statusResp.status === 'completed' && statusResp.result) {
              sttResult = statusResp.result;
              break;
            }
            if (statusResp.status === 'failed') {
              throw new Error(
                statusResp.error_message || statusResp.error || 'Batch transcription failed.'
              );
            }
          }
          if (!sttResult) {
            throw new Error('Batch transcription timed out while waiting for Sarvam job completion.');
          }
        }

        if (
          sttResult?.diarization_available &&
          Array.isArray(sttResult?.segments) &&
          sttResult.segments.length > 0
        ) {
          setActiveConsultation((prev) => ({
            ...prev,
            processingMode: 'live',
            language: sttResult.detected_language || prev.language,
            hasDiarizedSpeakers: true,
            limitationNote: sttResult.limitation_note || '',
            rawSttResult: sttResult,
            transcript: mapTranscriptionSegments(sttResult),
          }));
          setLastActiveStage('SPEAKER_MAPPING');
          setConsultationState('SPEAKER_MAPPING');
          return;
        }

        if (providerStatus?.gemini_configured && sttResult?.transcript) {
          setProcessingStatusText('Extracting structured clinical note...');
          const extractResp = await extractClinicalNote({
            consultationId: activeConsultation.id,
            consentToken: activeConsultation.consent?.consentToken,
            transcript: sttResult.transcript,
            detectedLanguage: sttResult.detected_language,
          });
          setActiveConsultation((prev) =>
            mapLiveResponseToConsultation(extractResp, prev, sttResult)
          );
        } else {
          setActiveConsultation((prev) => ({
            ...prev,
            processingMode: 'live',
            language: sttResult?.detected_language || prev.language,
            hasDiarizedSpeakers: Boolean(sttResult?.diarization_available),
            limitationNote: sttResult?.limitation_note || '',
            transcript: mapTranscriptionSegments(sttResult),
          }));
          if (!providerStatus?.gemini_configured) {
            setProcessingError(
              'Sarvam transcription succeeded, but Gemini extraction is not configured. Complete the clinical note manually in Review.'
            );
          }
        }
      } catch (err) {
        setProcessingError(
          `${err.message} You can still complete or edit the clinical note manually in Review.`
        );
      } finally {
        setIsProcessing(false);
        setProcessingStatusText('');
      }
    } else if (activeConsultation?.isLive && liveTranscriptSegments.length > 0) {
      setActiveConsultation((prev) => ({
        ...prev,
        processingMode: 'browser-fallback',
        transcript: liveTranscriptSegments,
      }));
    }

    setLastActiveStage('REVIEW');
    setConsultationState('REVIEW');
  };

  const handleConfirmSpeakerMapping = async (mappings) => {
    if (!activeConsultation?.rawSttResult) return;
    setIsProcessing(true);
    setProcessingError('');
    setIsApproved(false);

    const sttResult = activeConsultation.rawSttResult;
    try {
      const mappingResp = await saveSpeakerRoleMapping({
        consultationId: activeConsultation.id,
        consentToken: activeConsultation.consent?.consentToken,
        mappings,
        segments: sttResult.segments || [],
      });
      const roleAttributedSegments = mappingResp.role_attributed_segments || [];

      if (providerStatus?.gemini_configured && sttResult.transcript) {
        const extractResp = await extractClinicalNote({
          consultationId: activeConsultation.id,
          consentToken: activeConsultation.consent?.consentToken,
          transcript: sttResult.transcript,
          detectedLanguage: sttResult.detected_language,
          roleAttributedSegments,
          speakerMappings: mappings,
        });
        setActiveConsultation((prev) => ({
          ...mapLiveResponseToConsultation(extractResp, prev, sttResult),
          speakerMappings: mappings,
          roleAttributedSegments,
        }));
      } else {
        setActiveConsultation((prev) => ({
          ...prev,
          speakerMappings: mappings,
          speakerMappingConfirmed: true,
          roleAttributedSegments,
          transcript: mapTranscriptionSegments(sttResult, roleAttributedSegments),
        }));
      }
      setLastActiveStage('REVIEW');
      setConsultationState('REVIEW');
    } catch (err) {
      setProcessingError(err.message);
    } finally {
      setIsProcessing(false);
    }
  };

  const handleUpdateClinicalNote = (updatedNote) => {
    setIsApproved(false);
    setActiveConsultation((prev) => ({
      ...prev,
      clinicalNote: updatedNote,
    }));
  };

  const handleUpdatePatientSummary = (updatedSummary) => {
    setIsApproved(false);
    setActiveConsultation((prev) => ({
      ...prev,
      patientSummary: updatedSummary,
    }));
  };

  const handleApprove = async () => {
    if (unresolvedIssues.length > 0 || !activeConsultation) return;

    if (apiHealth?.status === 'ok') {
      try {
        setProcessingError('');
        await approveConsultation({
          consultationId: activeConsultation.id,
          patientSummary: activeConsultation.patientSummary,
          prescription: activeConsultation.clinicalNote.prescription,
          speakerMappings: activeConsultation.speakerMappings || [],
        });
      } catch (err) {
        setProcessingError(err.message);
        return;
      }
    }

    setIsApproved(true);
    setLastActiveStage('AUDIO_READY');
    setConsultationState('AUDIO_READY');

    const now = new Date();
    const summaryEntry = {
      id: activeConsultation.id,
      title: activeConsultation.title,
      language: activeConsultation.patientSummary.language,
      chiefComplaint: activeConsultation.clinicalNote.chiefComplaint,
      assessment: activeConsultation.clinicalNote.assessment,
      completedAt: now.toISOString(),
      completedTimeLabel: now.toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit',
      }),
    };

    setRecentConsultations((prev) => {
      const filtered = prev.filter((item) => item.id !== summaryEntry.id);
      return [summaryEntry, ...filtered].slice(0, 5);
    });
  };

  const handleReturnToDashboard = () => {
    setConsultationState('IDLE');
  };

  const handleResumeActive = () => {
    if (!activeConsultation) return;
    setConsultationState(lastActiveStage);
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900">
      <AppHeader
        consultationState={consultationState}
        apiHealth={apiHealth}
        providerStatus={providerStatus}
      />

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
        {consultationState === 'IDLE' && dashboardNotice && (
          <div
            role="status"
            className="mb-6 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-[#D97706]"
          >
            {dashboardNotice}
          </div>
        )}

        {consultationState === 'IDLE' && (
          <ConsultationDashboard
            selectedLanguage={selectedLanguage}
            onSelectLanguage={setSelectedLanguage}
            onStartLiveConsultation={handleStartLiveConsultation}
            demoScenarios={DEMO_SCENARIOS}
            onLaunchDemo={handleLaunchDemo}
            recentConsultations={recentConsultations}
            activeConsultation={activeConsultation}
            onResumeActive={handleResumeActive}
          />
        )}

        {consultationState === 'LISTENING' && activeConsultation && (
          <RecordingPanel
            consultation={activeConsultation}
            selectedLanguage={selectedLanguage}
            providerStatus={providerStatus}
            isProcessing={isProcessing}
            processingStatusText={processingStatusText}
            processingError={processingError}
            onEndAndReview={handleEndAndReview}
            onCancelToDashboard={handleReturnToDashboard}
          />
        )}

        {consultationState === 'SPEAKER_MAPPING' && activeConsultation && (
          <SpeakerMappingPanel
            consultationTitle={activeConsultation.title}
            segments={activeConsultation.rawSttResult?.segments || []}
            diarizationAvailable={Boolean(activeConsultation.hasDiarizedSpeakers)}
            initialMappings={activeConsultation.speakerMappings || []}
            isSubmitting={isProcessing}
            errorMessage={processingError}
            onConfirm={handleConfirmSpeakerMapping}
            onBackToDashboard={handleReturnToDashboard}
          />
        )}

        {consultationState === 'REVIEW' && activeConsultation && (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold text-slate-900">
                  Clinical Review: {activeConsultation.title}
                </h2>
                <p className="text-sm text-slate-500">
                  Verify the clinician SOAP note and patient summary before approval
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {activeConsultation.hasDiarizedSpeakers && activeConsultation.rawSttResult && (
                  <button
                    type="button"
                    onClick={() => {
                      setIsApproved(false);
                      setLastActiveStage('SPEAKER_MAPPING');
                      setConsultationState('SPEAKER_MAPPING');
                    }}
                    className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-teal-200 bg-teal-50 px-4 py-2 text-sm font-medium text-[#0F766E] transition hover:bg-teal-100"
                  >
                    <span>Reassign Speaker Roles</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleReturnToDashboard}
                  className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50"
                >
                  <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                  <span>Return to Dashboard</span>
                </button>
              </div>
            </div>

            {processingError && (
              <div
                role="alert"
                className="rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-[#D97706]"
              >
                {processingError}
              </div>
            )}

            {activeConsultation.isLive && activeConsultation.transcript?.length > 0 && (
              <div className="rounded-2xl border border-teal-200 bg-white p-5 shadow-xs">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Recognized Speech Transcript
                  </h3>
                  <span className="rounded-full border border-teal-200 bg-teal-50 px-2.5 py-0.5 text-xs font-medium text-[#0F766E]">
                    {activeConsultation.processingMode === 'live'
                      ? activeConsultation.hasDiarizedSpeakers
                        ? 'Sarvam Saaras Batch (Diarized) + Gemini Extraction'
                        : 'Sarvam Saaras + Gemini Extraction'
                      : 'Browser Web Speech API Fallback (No AI Clinical Extraction)'}
                  </span>
                </div>
                {activeConsultation.hasDiarizedSpeakers && (
                  <p className="mb-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                    Neutral speaker labels (`Speaker 00`, `Speaker 01`) indicate acoustic turns only; clinician verification is required to confirm speaker identity.
                  </p>
                )}
                {activeConsultation.limitationNote && (
                  <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-[#D97706]">
                    {activeConsultation.limitationNote}
                  </p>
                )}
                <div className="space-y-2 text-sm text-slate-700">
                  {activeConsultation.transcript.map((seg) => (
                    <p key={seg.id}>
                      <span className="font-mono text-xs text-slate-400">[{seg.time}] </span>
                      {seg.assignedRole && (
                        <span
                          className={`mr-1.5 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                            seg.assignedRole === 'DOCTOR'
                              ? 'border-teal-200 bg-teal-50 text-[#0F766E]'
                              : seg.assignedRole === 'PATIENT'
                              ? 'border-sky-200 bg-sky-50 text-sky-800'
                              : seg.assignedRole === 'CAREGIVER'
                              ? 'border-violet-200 bg-violet-50 text-violet-800'
                              : 'border-amber-200 bg-amber-50 text-[#D97706]'
                          }`}
                        >
                          {seg.assignedRole}
                        </span>
                      )}
                      {seg.speaker && seg.speaker !== 'Consultation' && (
                        <span className="mr-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-semibold text-slate-700">
                          {seg.speaker}
                        </span>
                      )}
                      {seg.text}
                    </p>
                  ))}
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
              <div className="space-y-6 lg:col-span-7">
                <VoiceCorrectionPanel
                  consultationId={activeConsultation.id}
                  clinicalNote={activeConsultation.clinicalNote}
                  selectedLanguage={selectedLanguage}
                  providerStatus={providerStatus}
                  auditEvents={activeConsultation.correctionAuditEvents || []}
                  onCorrectionApplied={(applyResp) => {
                    setIsApproved(false);
                    setActiveConsultation((prev) => ({
                      ...prev,
                      clinicalNote: applyResp.updated_clinical_note,
                      noiseWarning: applyResp.clarification_required
                        ? 'Updated field requires clinician verification before approval.'
                        : null,
                      correctionAuditEvents: [
                        ...(prev.correctionAuditEvents || []),
                        applyResp.audit_event,
                      ],
                    }));
                  }}
                />
                <ClinicalNoteCard
                  clinicalNote={activeConsultation.clinicalNote}
                  sourceEvidence={activeConsultation.sourceEvidence || []}
                  clinicalContext={{
                    historicalMedications: activeConsultation.historicalMedications || [],
                    caregiverContext: activeConsultation.caregiverContext || [],
                    unassignedClinicalFlags: activeConsultation.unassignedClinicalFlags || [],
                  }}
                  onUpdateClinicalNote={handleUpdateClinicalNote}
                />
              </div>
              <div className="lg:col-span-5">
                <PatientSummaryCard
                  patientSummary={activeConsultation.patientSummary}
                  onUpdateSummary={handleUpdatePatientSummary}
                  unresolvedIssues={unresolvedIssues}
                  noiseWarning={activeConsultation.noiseWarning}
                  isApproved={isApproved}
                  onApprove={handleApprove}
                />
              </div>
            </div>
          </div>
        )}

        {consultationState === 'AUDIO_READY' && activeConsultation && (
          <AudioPlayer
            consultation={activeConsultation}
            isApproved={isApproved}
            providerStatus={providerStatus}
            onBackToReview={() => {
              setLastActiveStage('REVIEW');
              setConsultationState('REVIEW');
            }}
            onReturnToDashboard={handleReturnToDashboard}
          />
        )}
        <ConsentModal
          isOpen={Boolean(pendingConsentDraft)}
          isSubmitting={isRecordingConsent}
          errorMessage={consentError}
          onAccept={handleAcceptConsent}
          onDecline={handleDeclineConsent}
          onCancel={handleCancelConsent}
        />
      </main>
    </div>
  );
}
