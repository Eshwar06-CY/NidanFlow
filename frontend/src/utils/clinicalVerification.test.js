import test from 'node:test';
import assert from 'node:assert/strict';
import {
  VERIFICATION_STATUS,
  getConsultationVerificationState,
} from './clinicalVerification.js';
import { getLanguageLabel } from '../data/languages.js';

test('1. Null or empty consultation returns NOT_ASSESSED and canApprove: false', () => {
  const result = getConsultationVerificationState();
  assert.equal(result.status, VERIFICATION_STATUS.NOT_ASSESSED);
  assert.equal(result.badge, 'NOT ASSESSED');
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.length > 0);
});

test('2. Live consultation draft with empty fields returns NOT_ASSESSED', () => {
  const draft = {
    id: 'live-123',
    isLive: true,
    extractionStatus: 'NOT_ASSESSED',
    clinicalNote: {
      chiefComplaint: '',
      symptomDuration: '',
      vitals: { bp: '', pulse: '', temperature: '' },
      assessment: '',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({ consultation: draft });
  assert.equal(result.status, VERIFICATION_STATUS.NOT_ASSESSED);
  assert.equal(result.badge, 'NOT ASSESSED');
  assert.equal(result.canApprove, false);
});

test('3. Explicit extraction failure with empty note returns EXTRACTION_FAILED', () => {
  const consultation = {
    id: 'live-456',
    isLive: true,
    extractionStatus: 'FAILED',
    extractionError: 'Gemini clinical extraction request timed out.',
    clinicalNote: {
      chiefComplaint: '',
      symptomDuration: '',
      vitals: { bp: '', pulse: '', temperature: '' },
      assessment: '',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({
    consultation,
    processingError: 'Gemini clinical extraction request timed out. You can still complete manually.',
  });
  assert.equal(result.status, VERIFICATION_STATUS.EXTRACTION_FAILED);
  assert.equal(result.badge, 'FAILED');
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.some((i) => i.includes('timed out') || i.includes('failed')));
});

test('4. Processing error with uncompleted extraction returns EXTRACTION_FAILED', () => {
  const consultation = {
    id: 'live-789',
    isLive: true,
    extractionStatus: 'NOT_ASSESSED',
    clinicalNote: {
      chiefComplaint: '',
      symptomDuration: '',
      vitals: {},
      assessment: '',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({
    consultation,
    processingError: '504 Deadline Exceeded',
  });
  assert.equal(result.status, VERIFICATION_STATUS.EXTRACTION_FAILED);
  assert.equal(result.canApprove, false);
});

test('5. Incomplete prescription triggers NEEDS_REVIEW and canApprove: false', () => {
  const consultation = {
    id: 'live-rx-incomplete',
    extractionStatus: 'COMPLETED',
    clinicalNote: {
      chiefComplaint: 'Headache',
      symptomDuration: '2 days',
      assessment: 'Tension headache',
      prescription: [
        {
          id: 'rx-1',
          medicine: 'Paracetamol',
          dosage: '', // missing dosage
          frequency: 'Twice daily',
          duration: '3 days',
          uncertain: false,
        },
      ],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.badge, 'MISSING');
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.some((i) => i.includes('Dosage is missing')));
});

test('6. Prescription with uncertain duration triggers NEEDS_REVIEW', () => {
  const consultation = {
    id: 'live-rx-uncertain',
    extractionStatus: 'COMPLETED',
    clinicalNote: {
      chiefComplaint: 'Cough',
      assessment: 'Upper respiratory infection',
      prescription: [
        {
          id: 'rx-2',
          medicine: 'Amoxicillin',
          dosage: '500 mg',
          frequency: 'Three times daily',
          duration: '5 days',
          uncertain: true, // marked uncertain
        },
      ],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.some((i) => i.includes('Duration is incomplete or marked uncertain')));
});

test('7. Missing fields or noise warning triggers NEEDS_REVIEW', () => {
  const consultation = {
    id: 'live-noise',
    extractionStatus: 'COMPLETED',
    missingFields: ['symptom_duration'],
    noiseWarning: 'One or more extracted fields require clinician verification.',
    clinicalNote: {
      chiefComplaint: 'Joint pain',
      assessment: 'Arthritis',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.length >= 2);
});

test('8. Valid consultation with fully specified prescription returns VERIFIED and canApprove: true', () => {
  const consultation = {
    id: 'live-ok',
    extractionStatus: 'COMPLETED',
    clinicalNote: {
      chiefComplaint: 'Acute gastroenteritis',
      symptomDuration: '2 days',
      assessment: 'Mild acute gastroenteritis',
      prescription: [
        {
          id: 'rx-3',
          medicine: 'Oral Rehydration Salts',
          dosage: '1 sachet in 1 liter water',
          frequency: 'As needed',
          duration: '2 days',
          uncertain: false,
        },
      ],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.badge, 'VERIFIED');
  assert.equal(result.canApprove, true);
  assert.equal(result.issues.length, 0);
});

test('9. Empty prescription list is valid when clinical notes exist and no meds prescribed', () => {
  const consultation = {
    id: 'live-no-meds',
    extractionStatus: 'COMPLETED',
    clinicalNote: {
      chiefComplaint: 'Routine wellness follow-up',
      symptomDuration: 'None',
      assessment: 'Healthy recovery, maintain hydration and diet',
      prescription: [], // Empty prescription is clinically valid here
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.badge, 'VERIFIED');
  assert.equal(result.canApprove, true);
  assert.equal(result.issues.length, 0);
});

test('10. Clinician manual recovery: entering notes after extraction failure transitions to VERIFIED', () => {
  const consultation = {
    id: 'live-recovered',
    extractionStatus: 'COMPLETED', // Doctor resolved/completed
    extractionError: null,
    clinicalNote: {
      chiefComplaint: 'Fever and chills (entered by clinician)',
      symptomDuration: '3 days',
      assessment: 'Viral pyrexia (verified by clinician)',
      prescription: [
        {
          id: 'rx-4',
          medicine: 'Paracetamol',
          dosage: '650 mg',
          frequency: 'Thrice daily',
          duration: '3 days',
          uncertain: false,
        },
      ],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.canApprove, true);
});

test('11. Demo scenario with valid clinical notes returns VERIFIED and canApprove: true', () => {
  const demoConsultation = {
    id: 'kannada-gastric',
    isDemo: true,
    extractionStatus: 'COMPLETED',
    clinicalNote: {
      chiefComplaint: 'Burning sensation in the stomach, discomfort after meals',
      symptomDuration: '5 days',
      assessment: 'Possible gastritis (Simulated Demo)',
      prescription: [
        {
          id: 'rx-kg-1',
          medicine: 'Demo-Antacid Suspension',
          dosage: '10 ml',
          frequency: 'Twice daily after meals',
          duration: '5 days',
          uncertain: false,
        },
      ],
    },
  };
  const result = getConsultationVerificationState({ consultation: demoConsultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.canApprove, true);
});

// ─── New regression tests (12–26) for patient-only handling, prescription state ───
// machine, localization semantics, and approval gating. Added for M8 refinement.

test('12. Patient-only fever transcript: NEEDS_REVIEW with awaiting-clinician message, canApprove: false', () => {
  // Simulates: "I have fever, so what to do now?" — no doctor segments
  const consultation = {
    id: 'live-patient-fever',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: false,
    clinicalNote: {
      chiefComplaint: 'fever',
      symptomDuration: '',
      assessment: '',       // Doctor has not assessed
      prescription: [],
    },
    missingFields: ['clinical_assessment', 'patient_advice'],
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.equal(result.isAwaitingClinician, true);
  assert.ok(result.issues.some((i) => i.toLowerCase().includes('awaiting clinician') || i.toLowerCase().includes('patient complaint')),
    'Should mention awaiting clinician');
  // Must NOT say "Missing field: clinical assessment" for patient-only consultations
  assert.ok(!result.issues.some((i) => i.includes('Missing field: clinical assessment')),
    'Should not flag clinical assessment as missing for patient-only consultation');
});

test('13. Patient-only transcript: approval button badge is AWAITING CLINICIAN', () => {
  const consultation = {
    id: 'live-patient-only',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: false,
    clinicalNote: {
      chiefComplaint: 'temperature spiking',
      assessment: '',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.badge, 'AWAITING CLINICIAN');
  assert.equal(result.canApprove, false);
});

test('14. Doctor assessment following patient complaint: fully specified → VERIFIED', () => {
  const consultation = {
    id: 'live-doctor-assessed',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    noMedicationPrescribed: false,
    clinicalNote: {
      chiefComplaint: 'fever',
      symptomDuration: '2 days',
      assessment: 'Viral fever, no complications',
      prescription: [
        {
          id: 'rx-1',
          medicine: 'Paracetamol',
          dosage: '500 mg',
          frequency: 'Twice daily',
          duration: '3 days',
          uncertain: false,
        },
      ],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.canApprove, true);
  assert.equal(result.isAwaitingClinician, false);
});

test('15. State B — Doctor assessed, explicitly no medication: empty rx list is valid', () => {
  const consultation = {
    id: 'live-no-meds-explicit',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    noMedicationPrescribed: true,  // Doctor assessed but no meds
    clinicalNote: {
      chiefComplaint: 'mild cold',
      assessment: 'Viral URI — rest and fluids advised, no medication needed',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.canApprove, true);
  // Must NOT say "Missing field: prescription" or similar
  assert.ok(!result.issues.some((i) => i.toLowerCase().includes('prescription')),
    'Should not flag empty prescription when no_medication_prescribed is true');
});

test('16. State C — Doctor prescribes complete medication: VERIFIED', () => {
  const consultation = {
    id: 'live-complete-rx',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    noMedicationPrescribed: false,
    clinicalNote: {
      chiefComplaint: 'throat infection',
      assessment: 'Bacterial tonsillitis',
      prescription: [
        {
          id: 'rx-1',
          medicine: 'Amoxicillin',
          dosage: '500 mg',
          frequency: 'Three times daily',
          duration: '7 days',
          uncertain: false,
        },
      ],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.canApprove, true);
});

test('17. State D — Doctor prescribes medication with missing duration: NEEDS_REVIEW', () => {
  const consultation = {
    id: 'live-missing-duration',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    noMedicationPrescribed: false,
    clinicalNote: {
      chiefComplaint: 'joint pain',
      assessment: 'Early osteoarthritis',
      prescription: [
        {
          id: 'rx-1',
          medicine: 'Ibuprofen',
          dosage: '400 mg',
          frequency: 'Twice daily',
          duration: '',  // Missing duration
          uncertain: false,
        },
      ],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.some((i) => i.includes('Duration is incomplete')),
    'Should flag missing duration');
});

test('18. Patient-mentioned medication does not appear in prescription issues', () => {
  // If backend correctly routes patient-mentioned medication to historicalMedications,
  // the prescription array should be empty with no issues for patient-only consultation.
  const consultation = {
    id: 'live-patient-historical',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: false,
    noMedicationPrescribed: false,
    historicalMedications: ['Metformin 500mg (Patient-mentioned)'],
    clinicalNote: {
      chiefComplaint: 'blood sugar management',
      assessment: '',
      prescription: [],  // Not a doctor prescription
    },
  };
  const result = getConsultationVerificationState({ consultation });
  // Should be awaiting clinician, not flagging prescription issues
  assert.equal(result.isAwaitingClinician, true);
  assert.ok(!result.issues.some((i) => i.toLowerCase().includes('medicine name is missing')),
    'Patient-historical medications should not generate prescription validation errors');
});

test('19. Caregiver-only consultation: awaiting clinician, canApprove: false', () => {
  const consultation = {
    id: 'live-caregiver',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: false,
    clinicalNote: {
      chiefComplaint: 'Patient has had fever since yesterday',
      assessment: '',
      prescription: [],
    },
    caregiverContext: ['Caregiver reported: fever since yesterday'],
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.canApprove, false);
  assert.equal(result.isAwaitingClinician, true);
});

test('20. Unassigned clinical flags: NEEDS_REVIEW and canApprove: false', () => {
  const consultation = {
    id: 'live-unassigned',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    clinicalNote: {
      chiefComplaint: 'chest pain',
      assessment: 'Possible angina',
      prescription: [],
    },
    lowConfidenceFields: ['vitals.unknown_source'],
    unassignedClinicalFlags: ['Vital measurement from UNKNOWN speaker requires clinician verification.'],
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
});

test('21. Localization — Kannada language label with Kannada summary text: language matches', () => {
  // Backend should return language='kn' only when Kannada text is actually available.
  // This test checks that our getLanguageLabel('kn') returns the right label.
  // (PatientSummaryCard uses getLanguageLabel(patientSummary.language))
  assert.ok(getLanguageLabel('kn').includes('Kannada'),
    'kn should resolve to Kannada label');
});

test('22. Localization — Hindi language label resolves correctly', () => {
  assert.ok(getLanguageLabel('hi').includes('Hindi'),
    'hi should resolve to Hindi label');
});

test('23. Localization — English language label does not resolve to Auto', () => {
  const label = getLanguageLabel('en');
  assert.equal(label, 'English', `en should resolve to 'English', got '${label}'`);
  assert.ok(!label.includes('Auto'), 'en should not resolve to Auto');
});

test('24. Localization — unknown language code falls back to Auto', () => {
  const label = getLanguageLabel('zh');
  assert.equal(label, 'Auto', 'Unknown language code should fall back to Auto');
});

test('25. Approval blocked: patient-only consultation, canApprove must be false', () => {
  const consultation = {
    id: 'live-block-approval',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: false,
    clinicalNote: {
      chiefComplaint: 'nausea and vomiting',
      assessment: '',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.canApprove, false,
    'Approval must be blocked when no doctor speech is detected');
});

test('26. Approval allowed: all clinical requirements satisfied', () => {
  const consultation = {
    id: 'live-approve-ok',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    noMedicationPrescribed: true,
    clinicalNote: {
      chiefComplaint: 'routine check-up',
      assessment: 'Patient is healthy. No medication required.',
      prescription: [],
    },
    missingFields: [],
    lowConfidenceFields: [],
    clarificationRequired: false,
    noiseWarning: null,
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.canApprove, true,
    'Approval must be allowed when all applicable clinical requirements are satisfied');
});

test('27. Doctor assessment with NOT_YET_DOCUMENTED prescription intent blocks approval', () => {
  const consultation = {
    id: 'live-doc-no-decision',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    prescriptionIntent: 'NOT_YET_DOCUMENTED',
    noMedicationPrescribed: false,
    clinicalNote: {
      chiefComplaint: 'mild headache',
      assessment: 'Tension headache',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.ok(
    result.issues.some((i) => i.includes('Prescription decision is not yet documented')),
    'Should flag undocumented prescription decision'
  );
});

test('28. Doctor explicitly states NO_MEDICATION_PRESCRIBED with other missing field does NOT auto-approve', () => {
  const consultation = {
    id: 'live-no-meds-missing-duration',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    prescriptionIntent: 'NO_MEDICATION_PRESCRIBED',
    noMedicationPrescribed: true,
    clinicalNote: {
      chiefComplaint: 'mild cold',
      assessment: 'Viral URI',
      prescription: [],
    },
    missingFields: ['symptom_duration', 'prescription'],
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.some((i) => i.includes('Missing field: symptom duration')));
  assert.ok(!result.issues.some((i) => i.includes('Missing field: prescription')));
});

test('29. All-UNKNOWN consultation with unassigned clinical flags blocks approval', () => {
  const consultation = {
    id: 'live-all-unknown',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: false,
    prescriptionIntent: 'NOT_YET_DOCUMENTED',
    unassignedClinicalFlags: [
      'Dietary advice (UNKNOWN): stop having high oily foods',
      'Medication instruction (UNKNOWN): take Cetirizine daily',
    ],
    clinicalNote: {
      chiefComplaint: 'cold, fever and slight chest pain',
      assessment: '',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.equal(result.isAwaitingClinician, true);
  assert.ok(
    result.issues.some((i) => i.includes('awaiting speaker verification')),
    'Should surface unassigned speaker verification issue'
  );
});

test('30. Doctor speech with unresolved unassigned clinical flags still blocks approval', () => {
  const consultation = {
    id: 'live-mixed-unknown',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    prescriptionIntent: 'NO_MEDICATION_PRESCRIBED',
    unassignedClinicalFlags: ['Speaker attribution unresolved: UNKNOWN segment present.'],
    clinicalNote: {
      chiefComplaint: 'cold',
      assessment: 'Mild URI',
      prescription: [],
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.some((i) => i.includes('awaiting speaker verification')));
});

test('31. Empty patient explanation or English reference blocks approval', () => {
  const consultation = {
    id: 'live-empty-summary',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    prescriptionIntent: 'NO_MEDICATION_PRESCRIBED',
    clinicalNote: {
      chiefComplaint: 'Mild URI',
      assessment: 'Viral URI',
      prescription: [],
    },
    patientSummary: {
      language: 'en',
      localizedText: '',
      englishText: '',
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
  assert.ok(result.issues.some((i) => i.includes('Patient explanation is missing')));
});

test('32. Generic placeholder summary does not count as completed and blocks approval', () => {
  const consultation = {
    id: 'live-placeholder-summary',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    prescriptionIntent: 'NO_MEDICATION_PRESCRIBED',
    clinicalNote: {
      chiefComplaint: 'Mild URI',
      assessment: 'Viral URI',
      prescription: [],
    },
    patientSummary: {
      language: 'en',
      localizedText: 'Please follow the clinician-approved instructions.',
      englishText: 'Please follow the clinician-approved instructions.',
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.NEEDS_REVIEW);
  assert.equal(result.canApprove, false);
});

test('33. Clinician-edited non-placeholder summary transitions to VERIFIED', () => {
  const consultation = {
    id: 'live-edited-summary',
    isDemo: false,
    extractionStatus: 'COMPLETED',
    hasDoctorSpeech: true,
    prescriptionIntent: 'NO_MEDICATION_PRESCRIBED',
    clinicalNote: {
      chiefComplaint: 'Mild URI',
      assessment: 'Viral URI',
      prescription: [],
    },
    patientSummary: {
      language: 'en',
      localizedText: 'Rest and take warm fluids; no medicines are required.',
      englishText: 'Rest and take warm fluids; no medicines are required.',
    },
  };
  const result = getConsultationVerificationState({ consultation });
  assert.equal(result.status, VERIFICATION_STATUS.VERIFIED);
  assert.equal(result.canApprove, true);
});
