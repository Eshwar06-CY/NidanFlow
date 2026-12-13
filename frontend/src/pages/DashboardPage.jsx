import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { ArrowLeft, Info, Lock, ShieldCheck } from 'lucide-react';
import { AppHeader } from '../components/AppHeader';
import { ConsultationDashboard } from '../components/ConsultationDashboard';
import { PatientRegistryPanel } from '../components/workspace/PatientRegistryPanel';
import { RecordingPanel } from '../components/RecordingPanel';
import { ClinicalNoteCard } from '../components/ClinicalNoteCard';
import { PatientSummaryCard } from '../components/PatientSummaryCard';
import { AudioPlayer } from '../components/AudioPlayer';
import { ConsentModal, CONSENT_VERSION } from '../components/ConsentModal';
import { SpeakerMappingPanel } from '../components/SpeakerMappingPanel';
import { VoiceCorrectionPanel } from '../components/VoiceCorrectionPanel';
import { useAuth } from '../context/AuthContext';
import { DEMO_SCENARIOS } from '../data/demoScenarios';
import { checkBackendHealth, fetchProviderStatus } from '../services/healthService';
import {
  approveConsultation,
  extractTenantClinicalRecord,
  getClinicalContentHash,
  getTenantTranscriptionStatus,
  listConsultations,
  recordTenantConsent,
  saveTenantSpeakerMapping,
  submitTenantTranscription,
} from '../services/tenantClinicalService';
import { getConsultationVerificationState } from '../utils/clinicalVerification';

function cloneScenario(scenario, selectedLanguage) {
  return {
    ...scenario,
    processingMode: 'demo',
    isDemo: true,
    extractionStatus: 'COMPLETED',
    validationStatus: 'VERIFIED',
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
    entrySource: 'AI_EXTRACTED',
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
    extractionStatus: 'COMPLETED',
    extractionError: null,
    validationStatus: apiResult.validation_status || 'VERIFIED',
    missingFields: apiResult.missing_fields || [],
    lowConfidenceFields: apiResult.low_confidence_fields || [],
    clarificationRequired: Boolean(apiResult.clarification_required),
    language: apiResult.patient_summary?.language || sttOverride?.detected_language || currentDraft.language,
    noiseWarning: apiResult.clarification_required
      ? 'One or more extracted fields require clinician verification before approval.'
      : null,
    hasDiarizedSpeakers: Boolean(sttOverride?.diarization_available),
    limitationNote: sttOverride?.limitation_note || '',
    speakerMappingConfirmed: Boolean(apiResult.speaker_mapping_confirmed),
    hasDoctorSpeech: Boolean(apiResult.has_doctor_speech),
    prescriptionIntent:
      apiResult.prescription_intent ||
      (apiResult.no_medication_prescribed ? 'NO_MEDICATION_PRESCRIBED' : 'NOT_YET_DOCUMENTED'),
    noMedicationPrescribed:
      apiResult.prescription_intent === 'NO_MEDICATION_PRESCRIBED' ||
      Boolean(apiResult.no_medication_prescribed),
    historicalMedications: apiResult.historical_medications || [],
    allergies: apiResult.allergies || [],
    medicalHistory: apiResult.medical_history || [],
    caregiverContext: apiResult.caregiver_context || [],
    unassignedClinicalFlags: apiResult.unassigned_clinical_flags || [],
    fieldProvenance: apiResult.field_provenance || {},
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
  const location = useLocation();
  const { user, memberships, activeClinicId, activeRole, isAuthenticated, isRestoring } = useAuth();
  const clinicId = activeClinicId || '';
  const activeMembership = memberships.find((m) => m.clinic_id === clinicId);
  const clinicName = activeMembership?.clinic_name || location.state?.clinicName || '';

  const [workspaceMode, setWorkspaceMode] = useState(isAuthenticated && clinicId ? 'LIVE' : 'DEMO');
  const [selectedPatient, setSelectedPatient] = useState(null);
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

  const verificationState = useMemo(
    () =>
      getConsultationVerificationState({
        consultation: activeConsultation,
        processingError,
      }),
    [activeConsultation, processingError]
  );

  const unresolvedIssues = useMemo(
    () => verificationState.issues || [],
    [verificationState]
  );

  const handleStartLiveConsultation = () => {
    setWorkspaceMode('LIVE');
    setConsultationState('IDLE');
    setDashboardNotice('');
  };

  const handleConsultationCreated = (serverConsultation, patient) => {
    const draft = {
      id: serverConsultation.id,
      patientId: patient.patient_id,
      patientName: patient.full_name,
      clinicPatientNumber: patient.clinic_patient_number,
      clinicId: serverConsultation.clinic_id,
      title: `${patient.full_name} (${patient.clinic_patient_number})`,
      isLive: true,
      isDemo: false,
      processingMode: 'live',
      extractionStatus: 'NOT_ASSESSED',
      validationStatus: 'NOT_ASSESSED',
      language: patient.preferred_language || selectedLanguage || 'auto',
      hasDiarizedSpeakers: false,
      speakerMappingConfirmed: false,
      speakerMappings: [],
      roleAttributedSegments: [],
      rawSttResult: null,
      transcript: [],
      detectedPills: [],
      sourceEvidence: [],
      historicalMedications: [],
      allergies: [],
      medicalHistory: [],
      caregiverContext: [],
      unassignedClinicalFlags: [],
      fieldProvenance: {},
      clinicalNote: {
        chiefComplaint: '',
        symptomDuration: '',
        vitals: {
          bp: '',
          pulse: '',
          temperature: '',
          doctorMeasured: [],
          patientReported: [],
          caregiverReported: [],
          unknownSource: [],
        },
        assessment: '',
        prescription: [],
      },
      patientSummary: {
        language: patient.preferred_language || selectedLanguage || 'auto',
        localizedText: '',
        englishText: '',
      },
    };
    setSelectedLanguage(patient.preferred_language || 'auto');
    setPendingConsentDraft(draft);
    setConsentError('');
    setDashboardNotice('');
  };

  const handleConsultationRecovered = (bundle) => {
    const cons = bundle?.consultation;
    if (!cons?.id) return;
    const pat = bundle.patient;
    const segs = bundle.transcript_segments || [];
    const maps = bundle.speaker_mappings || [];
    const latestVer = bundle.latest_clinical_record_version;
    const rxItems = bundle.prescription_items || [];

    const recovered = {
      id: cons.id,
      patientId: cons.patient_id,
      patientName: pat?.full_name || 'Recovered Patient',
      clinicPatientNumber: pat?.clinic_patient_number || '',
      clinicId: cons.clinic_id,
      title: pat ? `${pat.full_name} (${pat.clinic_patient_number})` : `Consultation ${cons.id.slice(0, 8)}`,
      isLive: true,
      isDemo: false,
      processingMode: 'live',
      extractionStatus: latestVer ? 'COMPLETED' : 'NOT_ASSESSED',
      validationStatus: latestVer ? 'NEEDS_REVIEW' : 'NOT_ASSESSED',
      language: latestVer?.detected_language || pat?.preferred_language || 'auto',
      hasDiarizedSpeakers: segs.length > 0,
      speakerMappingConfirmed: Boolean(maps.length > 0),
      detectedPills: [],
      speakerMappings: maps.map((m) => ({
        speaker_id: m.speaker_id,
        assigned_role: m.assigned_role,
      })),
      transcript: segs.map((s) => ({
        id: s.segment_reference,
        time:
          s.start_time != null || s.end_time != null
            ? `${formatSegmentTimestamp(s.start_time)} - ${formatSegmentTimestamp(s.end_time)}`
            : '00:00',
        speaker: s.speaker_id,
        text: s.transcript_text,
      })),
      rawSttResult: segs.length
        ? {
            transcript: segs.map((s) => s.transcript_text).join('\n'),
            detected_language: latestVer?.detected_language || pat?.preferred_language || 'auto',
            diarization_available: true,
            segments: segs.map((s) => ({
              segment_id: s.segment_reference,
              speaker_id: s.speaker_id,
              start_time: s.start_time,
              end_time: s.end_time,
              text: s.transcript_text,
            })),
          }
        : null,
      clinicalRecordVersionId: latestVer?.id || null,
      versionNumber: latestVer?.version_number || null,
      serverContentHash: latestVer?.content_hash || bundle.active_approval?.content_hash || null,
      approvalId: bundle.active_approval?.id || null,
      prescriptionIntent: latestVer?.prescription_intent || 'NOT_YET_DOCUMENTED',
      historicalMedications: latestVer?.historical_medications || [],
      allergies: latestVer?.allergies || [],
      medicalHistory: latestVer?.medical_history || [],
      caregiverContext: latestVer?.caregiver_context || [],
      unassignedClinicalFlags: latestVer?.unassigned_clinical_flags || [],
      clinicalNote: {
        chiefComplaint: latestVer?.chief_complaint || '',
        symptomDuration: latestVer?.symptom_duration || '',
        vitals: {
          bp: latestVer?.vitals?.bp || '',
          pulse: latestVer?.vitals?.pulse || '',
          temperature: latestVer?.vitals?.temperature || '',
          doctorMeasured: latestVer?.vitals?.doctor_measured || [],
          patientReported: latestVer?.patient_reported_vitals?.readings || [],
          caregiverReported: latestVer?.vitals?.caregiver_reported || [],
          unknownSource: latestVer?.vitals?.unknown_source || [],
        },
        assessment: latestVer?.clinical_assessment || '',
        prescription: rxItems.map((rx) => ({
          id: rx.id,
          medicine: rx.medicine_name,
          dosage: rx.dosage || '',
          frequency: rx.frequency || '',
          duration: rx.duration || '',
          uncertain: Boolean(rx.uncertain),
          entrySource: rx.source_type || 'AI_EXTRACTED',
        })),
      },
      patientSummary: {
        language: latestVer?.patient_summary?.language || pat?.preferred_language || 'en',
        localizedText: latestVer?.patient_summary?.localized_text || '',
        englishText: latestVer?.patient_summary?.english_text || '',
      },
      consent: {
        recordingConsented: bundle.latest_consent?.decision === 'GRANTED',
        consentVersion: bundle.latest_consent?.consent_version || CONSENT_VERSION,
        recordedAt: bundle.latest_consent?.captured_at || '',
        consentToken: '',
      },
    };
    setActiveConsultation(recovered);
    setIsApproved(Boolean(bundle.active_approval));
    setDashboardNotice(
      'Consultation loaded from PostgreSQL. Capture fresh recording consent if you need to transcribe or re-extract.'
    );
    const targetStage = latestVer ? 'REVIEW' : segs.length ? 'SPEAKER_MAPPING' : 'IDLE';
    setLastActiveStage(targetStage);
    setConsultationState(targetStage);
  };

  const handleAcceptConsent = async ({ caregiverSharingAccepted }) => {
    if (!pendingConsentDraft || isRecordingConsent) return;
    if (!isAuthenticated || !clinicId) {
      setConsentError('Authenticated clinic session required before recording consent.');
      return;
    }
    setIsRecordingConsent(true);
    setConsentError('');

    try {
      const res = await recordTenantConsent({
        clinicId,
        consultationId: pendingConsentDraft.id,
        decision: 'GRANTED',
        consentVersion: CONSENT_VERSION,
      });
      const consentRecord = {
        recordingConsented: res.decision === 'GRANTED',
        caregiverSharingConsented: Boolean(caregiverSharingAccepted),
        consentVersion: res.consent_version,
        recordedAt: res.captured_at,
        expiresAt: res.expires_at,
        consentToken: res.consent_token || '',
      };

      setActiveConsultation({
        ...pendingConsentDraft,
        detectedPills: Array.isArray(pendingConsentDraft.detectedPills)
          ? pendingConsentDraft.detectedPills
          : [],
        transcript: Array.isArray(pendingConsentDraft.transcript)
          ? pendingConsentDraft.transcript
          : [],
        consent: consentRecord,
      });
      setPendingConsentDraft(null);
      setIsApproved(false);
      setProcessingError('');
      setLastActiveStage('LISTENING');
      setConsultationState('LISTENING');
    } catch (err) {
      setConsentError(err?.message || 'Unable to record patient consent. Please try again.');
    } finally {
      setIsRecordingConsent(false);
    }
  };

  const handleDeclineConsent = async () => {
    if (!pendingConsentDraft) return;
    if (isAuthenticated && clinicId) {
      try {
        await recordTenantConsent({
          clinicId,
          consultationId: pendingConsentDraft.id,
          decision: 'DECLINED',
          consentVersion: CONSENT_VERSION,
        });
      } catch {
        // Non-fatal if decline logging fails; microphone remains blocked.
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
        const submitResp = await submitTenantTranscription({
          clinicId,
          consultationId: activeConsultation.id,
          consentToken: activeConsultation.consent?.consentToken,
          audioBlob,
          mimeType: audioBlob.type || 'audio/webm',
          language: selectedLanguage,
          durationSeconds,
        });

        let sttResult = submitResp.result;
        if (submitResp.routing_mode === 'batch' && submitResp.status === 'processing') {
          setProcessingStatusText('Transcribing multi-minute audio with speaker diarization...');
          const maxAttempts = 120;
          for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
            await new Promise((resolve) => setTimeout(resolve, 2500));
            const statusResp = await getTenantTranscriptionStatus({
              clinicId,
              consultationId: activeConsultation.id,
              jobId: submitResp.job_id,
              consentToken: activeConsultation.consent?.consentToken,
            });
            if (statusResp.status === 'completed' && Array.isArray(statusResp.segments)) {
              sttResult = {
                transcript: statusResp.segments.map((s) => s.transcript_text).join('\n'),
                detected_language: statusResp.segments[0]?.language || selectedLanguage,
                diarization_available: statusResp.segments.length > 0,
                segments: statusResp.segments.map((s) => ({
                  segment_id: s.segment_reference,
                  speaker_id: s.speaker_id,
                  start_time: s.start_time,
                  end_time: s.end_time,
                  text: s.transcript_text,
                })),
              };
              break;
            }
            if (statusResp.status === 'failed') {
              throw new Error(
                statusResp.error_message || 'Batch transcription failed.'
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
          setActiveConsultation((prev) => ({
            ...prev,
            processingMode: 'live',
            language: sttResult.detected_language || prev.language,
            rawSttResult: sttResult,
            transcript: mapTranscriptionSegments(sttResult),
          }));
          setProcessingStatusText('Extracting structured clinical note...');
          const extractResp = await extractClinicalNote({
            consultationId: activeConsultation.id,
            consentToken: activeConsultation.consent?.consentToken,
            transcript: sttResult.transcript,
            detectedLanguage: sttResult.detected_language,
            languagePreference: selectedLanguage,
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
            extractionStatus: !providerStatus?.gemini_configured ? 'FAILED' : 'NOT_ASSESSED',
            extractionError: !providerStatus?.gemini_configured
              ? 'Gemini extraction is not configured.'
              : null,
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
        setActiveConsultation((prev) =>
          prev
            ? {
                ...prev,
                extractionStatus: 'FAILED',
                extractionError: err.message,
              }
            : prev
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

  const handleConfirmSpeakerMapping = async (mappings, segmentOverrides = []) => {
    if (!activeConsultation?.rawSttResult) return;
    setIsProcessing(true);
    setProcessingError('');
    setIsApproved(false);

    const sttResult = activeConsultation.rawSttResult;
    // Invalidate previously generated clinical note, prescription, and patient summary
    // immediately on speaker reassignment so stale unverified results are never retained.
    setActiveConsultation((prev) =>
      prev
        ? {
            ...prev,
            extractionStatus: 'NOT_ASSESSED',
            extractionError: null,
            hasDoctorSpeech: false,
            prescriptionIntent: 'NOT_YET_DOCUMENTED',
            noMedicationPrescribed: false,
            missingFields: [],
            lowConfidenceFields: [],
            clarificationRequired: false,
            noiseWarning: null,
            historicalMedications: [],
            caregiverContext: [],
            unassignedClinicalFlags: [],
            sourceEvidence: [],
            clinicalNote: {
              chiefComplaint: '',
              symptomDuration: '',
              vitals: {
                bp: '',
                pulse: '',
                temperature: '',
                doctorMeasured: [],
                patientReported: [],
                caregiverReported: [],
                unknownSource: [],
              },
              assessment: '',
              prescription: [],
            },
            patientSummary: {
              language: prev.patientSummary?.language || prev.language,
              localizedText: '',
              englishText: '',
            },
          }
        : prev
    );

    try {
      const mappingResp = await saveTenantSpeakerMapping({
        clinicId,
        consultationId: activeConsultation.id,
        consentToken: activeConsultation.consent?.consentToken,
        mappings,
        segmentOverrides,
        clinicianConfirmed: true,
      });
      const roleAttributedSegments = mappingResp.role_attributed_segments || [];

      if (providerStatus?.gemini_configured && sttResult.transcript) {
        const extractResp = await extractTenantClinicalRecord({
          clinicId,
          consultationId: activeConsultation.id,
          consentToken: activeConsultation.consent?.consentToken,
          languagePreference: selectedLanguage,
          detectedLanguage: sttResult.detected_language,
        });
        const proc = extractResp.process_response || extractResp;
        setActiveConsultation((prev) => ({
          ...mapLiveResponseToConsultation(proc, prev, sttResult),
          clinicalRecordVersionId: extractResp.clinical_record_version_id,
          versionNumber: extractResp.version_number,
          serverContentHash: extractResp.content_hash || null,
          approvalId: null,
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
          extractionStatus: !providerStatus?.gemini_configured ? 'FAILED' : 'NOT_ASSESSED',
          extractionError: !providerStatus?.gemini_configured
            ? 'Gemini extraction is not configured.'
            : null,
        }));
      }
      setLastActiveStage('REVIEW');
      setConsultationState('REVIEW');
    } catch (err) {
      setProcessingError(err.message);
      setActiveConsultation((prev) =>
        prev
          ? {
              ...prev,
              extractionStatus: 'FAILED',
              extractionError: err.message,
            }
          : prev
      );
    } finally {
      setIsProcessing(false);
    }
  };

  const handleUpdateClinicalNote = (updatedNote) => {
    setIsApproved(false);
    setActiveConsultation((prev) => ({
      ...prev,
      clinicalNote: updatedNote,
      extractionError: null,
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
    if (!verificationState.canApprove || !activeConsultation) return;

    // Live Mode approval calls the authenticated V2 endpoint with a server-returned
    // canonical SHA-256 content_hash. Never fall back to unauthenticated legacy R1 approval.
    if (activeConsultation.isLive && !activeConsultation.isDemo) {
      if (!activeClinicId || !activeConsultation.clinicalRecordVersionId) {
        setProcessingError(
          'Cannot approve yet: missing active clinic context or persisted clinical record version.'
        );
        return;
      }
      setProcessingError('');
      try {
        const hashResp = await getClinicalContentHash({
          clinicId: activeClinicId,
          consultationId: activeConsultation.id,
          versionId: activeConsultation.clinicalRecordVersionId,
        });
        const approveResp = await approveConsultation({
          clinicId: activeClinicId,
          consultationId: activeConsultation.id,
          clinicalRecordVersionId: activeConsultation.clinicalRecordVersionId,
          contentHash: hashResp.content_hash,
        });
        setActiveConsultation((prev) =>
          prev
            ? {
                ...prev,
                serverContentHash: approveResp.content_hash || hashResp.content_hash,
                approvalId: approveResp.approval_id,
              }
            : prev
        );
      } catch (err) {
        setIsApproved(false);
        setProcessingError(err.message || 'Clinical approval failed. Record remains saved as DRAFT.');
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
    <div className="min-h-screen bg-[#FAF7F2] text-[#0F1E2E]">
      <AppHeader
        consultationState={consultationState}
        apiHealth={apiHealth}
        providerStatus={providerStatus}
        workspaceMode={activeConsultation?.isDemo ? 'DEMO' : workspaceMode}
        clinicName={clinicName}
        doctorName={user?.full_name || ''}
      />

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
        {/* Mode Switcher (only shown at workspace home) */}
        {consultationState === 'IDLE' && (
          <div className="mb-6 flex flex-wrap items-center justify-between gap-4 border border-[#E4DDD0] bg-white p-4">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setWorkspaceMode('LIVE');
                  setDashboardNotice('');
                }}
                className={`cursor-pointer px-4 py-2 text-xs font-semibold uppercase tracking-wider transition-colors ${
                  workspaceMode === 'LIVE'
                    ? 'bg-[#0F766E] text-white'
                    : 'border border-[#E4DDD0] bg-[#FAF7F2] text-[#0F1E2E] hover:border-[#0F766E]'
                }`}
              >
                Live Clinic Mode
              </button>
              <button
                type="button"
                onClick={() => {
                  setWorkspaceMode('DEMO');
                  setDashboardNotice('');
                }}
                className={`cursor-pointer px-4 py-2 text-xs font-semibold uppercase tracking-wider transition-colors ${
                  workspaceMode === 'DEMO'
                    ? 'bg-[#0F1E2E] text-white'
                    : 'border border-[#E4DDD0] bg-[#FAF7F2] text-[#0F1E2E] hover:border-[#0F766E]'
                }`}
              >
                Demo Mode (Isolated)
              </button>
            </div>
            <p className="text-xs text-[#4A5A6A]">
              {workspaceMode === 'LIVE'
                ? 'Authenticated V2 clinic workflow · Server-issued patient & consultation IDs'
                : 'Isolated demonstration scenarios · Never writes to real clinic records'}
            </p>
          </div>
        )}

        {consultationState === 'IDLE' && dashboardNotice && (
          <div
            role="status"
            className="mb-6 border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900"
          >
            {dashboardNotice}
          </div>
        )}

        {consultationState === 'IDLE' && workspaceMode === 'LIVE' && (
          isRestoring ? (
            <div className="border border-[#E4DDD0] bg-white p-8 text-center text-sm text-[#4A5A6A]">
              Verifying authenticated clinic session…
            </div>
          ) : !isAuthenticated || !clinicId ? (
            <div className="border border-[#E4DDD0] bg-white p-8">
              <div className="flex items-start gap-3">
                <Lock className="mt-0.5 h-5 w-5 shrink-0 text-[#0F766E]" aria-hidden="true" />
                <div>
                  <h2 className="font-editorial text-2xl text-[#0F1E2E]">
                    Clinic sign-in required for Live Mode
                  </h2>
                  <p className="mt-2 max-w-2xl text-sm text-[#4A5A6A]">
                    Live consultations use authenticated, clinic-scoped V2 APIs and PostgreSQL
                    persistence. Sign in through the Clinic Portal or switch to isolated Demo Mode
                    to explore the clinical review workflow.
                  </p>
                  <div className="mt-5 flex flex-wrap gap-3">
                    <Link
                      to="/clinic/login"
                      state={{ from: { pathname: '/clinic/dashboard' } }}
                      className="bg-[#0F766E] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#0D5E58]"
                    >
                      Sign In to Clinic Portal
                    </Link>
                    <button
                      type="button"
                      onClick={() => setWorkspaceMode('DEMO')}
                      className="cursor-pointer border border-[#E4DDD0] bg-[#FAF7F2] px-5 py-2.5 text-sm font-medium text-[#0F1E2E] hover:border-[#0F766E]"
                    >
                      Use Demo Mode
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-3 border border-[#0F766E]/25 bg-[#E6EFEA]/60 px-4 py-3 text-xs text-[#0F1E2E]">
                <span className="inline-flex items-center gap-2 font-medium">
                  <ShieldCheck className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
                  <span>
                    Active Clinic: <strong>{clinicName || clinicId}</strong> · Role:{' '}
                    <strong>{activeRole || 'UNKNOWN'}</strong>
                  </span>
                </span>
                <span>Authenticated V2 API boundary active</span>
              </div>
              <PatientRegistryPanel
                clinicId={clinicId}
                clinicName={clinicName}
                selectedPatient={selectedPatient}
                onSelectPatient={setSelectedPatient}
                onConsultationCreated={handleConsultationCreated}
                onConsultationRecovered={handleConsultationRecovered}
              />
            </div>
          )
        )}

        {consultationState === 'IDLE' && workspaceMode === 'DEMO' && (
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
                {activeConsultation.isDemo ? (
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
                ) : (
                  <div
                    role="status"
                    className="flex items-start gap-2.5 border border-[#0F766E]/30 bg-[#E6EFEA]/70 p-4 text-xs text-[#0F1E2E]"
                  >
                    <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]" aria-hidden="true" />
                    <div className="space-y-1">
                      <p>
                        <strong>Authenticated V2 Clinical Integrity Active:</strong> Doctor
                        approval fetches the server-computed canonical SHA-256{' '}
                        <code>content_hash</code> before persisting approval. Synthesis and
                        patient sharing require explicit doctor approval.
                      </p>
                      {activeConsultation.serverContentHash && (
                        <p className="font-mono text-[11px] text-[#4A5A6A] break-all">
                          SHA-256: {activeConsultation.serverContentHash}
                        </p>
                      )}
                      {activeConsultation.approvalId && (
                        <p className="text-[11px] font-semibold text-[#0F766E]">
                          Approval ID: {activeConsultation.approvalId}
                        </p>
                      )}
                    </div>
                  </div>
                )}
                <ClinicalNoteCard
                  clinicalNote={activeConsultation.clinicalNote}
                  sourceEvidence={activeConsultation.sourceEvidence || []}
                  clinicalContext={{
                    historicalMedications: activeConsultation.historicalMedications || [],
                    allergies: activeConsultation.allergies || [],
                    medicalHistory: activeConsultation.medicalHistory || [],
                    caregiverContext: activeConsultation.caregiverContext || [],
                    unassignedClinicalFlags: activeConsultation.unassignedClinicalFlags || [],
                    fieldProvenance: activeConsultation.fieldProvenance || {},
                    prescriptionIntent: activeConsultation.prescriptionIntent,
                    isApproved,
                  }}
                  onUpdateClinicalNote={handleUpdateClinicalNote}
                />
              </div>
              <div className="lg:col-span-5">
                <PatientSummaryCard
                  patientSummary={activeConsultation.patientSummary}
                  onUpdateSummary={handleUpdatePatientSummary}
                  verificationState={verificationState}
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
