/**
 * Clinical Verification State Machine for NidanFlow AI.
 *
 * Distinguishes four clinical verification states:
 *   1. NOT_ASSESSED    – No extraction or validation has taken place.
 *   2. EXTRACTION_FAILED – Gemini extraction failed or timed out.
 *   3. NEEDS_REVIEW    – Required information is missing, uncertain, or incomplete.
 *   4. VERIFIED        – All applicable critical fields meet verification rules.
 *
 * Prescription states recognised:
 *   A. NOT_YET_DOCUMENTED  – No doctor speech detected; prescription not applicable yet.
 *   B. NO_MEDICATION_PRESCRIBED – Doctor assessed and explicitly prescribed nothing.
 *   C. PRESCRIBED_COMPLETE – Doctor prescribed medication with all required fields present.
 *   D. PRESCRIBED_INCOMPLETE – Doctor prescribed medication with one or more missing fields.
 */

export const VERIFICATION_STATUS = {
  NOT_ASSESSED: 'NOT_ASSESSED',
  EXTRACTION_FAILED: 'EXTRACTION_FAILED',
  NEEDS_REVIEW: 'NEEDS_REVIEW',
  VERIFIED: 'VERIFIED',
};

export const PRESCRIPTION_INTENT = {
  NOT_YET_DOCUMENTED: 'NOT_YET_DOCUMENTED',
  NO_MEDICATION_PRESCRIBED: 'NO_MEDICATION_PRESCRIBED',
  PRESCRIBED: 'PRESCRIBED',
};

const GENERIC_SUMMARY_PLACEHOLDERS = new Set([
  'please follow the clinician-approved instructions.',
]);

/**
 * Evaluates the clinical verification state of a consultation.
 *
 * @param {Object} options
 * @param {Object|null} options.consultation - The active consultation object
 * @param {string} [options.processingError] - Any active extraction or processing error message
 * @returns {Object} Verification state:
 *   { status, badge, title, description, issues, canApprove, isAwaitingClinician }
 */
export function getConsultationVerificationState({ consultation, processingError = '' } = {}) {
  if (!consultation) {
    return _notAssessedState('Consultation has not been clinically extracted or validated yet.');
  }

  const chiefComplaint = (consultation.clinicalNote?.chiefComplaint || '').trim();
  const assessment = (consultation.clinicalNote?.assessment || '').trim();
  const hasDocumentedClinicalContent = Boolean(chiefComplaint || assessment);

  // ── 1. Extraction Failed ──────────────────────────────────────────────────
  const isExplicitFailed =
    consultation.extractionStatus === 'FAILED' || Boolean(consultation.extractionError);
  const hasProcessingFailure =
    Boolean(processingError) && consultation.extractionStatus !== 'COMPLETED';

  if ((isExplicitFailed || hasProcessingFailure) && !hasDocumentedClinicalContent) {
    const errorText =
      consultation.extractionError ||
      processingError ||
      'Gemini clinical extraction request failed or timed out.';
    return {
      status: VERIFICATION_STATUS.EXTRACTION_FAILED,
      badge: 'FAILED',
      title: 'Clinical Extraction Failed',
      description: errorText,
      issues: [
        errorText,
        'Clinical information could not be verified automatically. Complete the clinical note manually before approval.',
      ],
      canApprove: false,
      isAwaitingClinician: false,
    };
  }

  // ── 2. Not Yet Assessed ───────────────────────────────────────────────────
  const isNotAssessed =
    (consultation.extractionStatus === 'NOT_ASSESSED' || !consultation.extractionStatus) &&
    !hasDocumentedClinicalContent &&
    !consultation.isDemo;

  if (isNotAssessed) {
    return _notAssessedState('Consultation audio has not been clinically extracted or validated yet.');
  }

  // ── 3. Collect Validation Issues ──────────────────────────────────────────
  const issues = [];

  // Determine whether doctor speech was detected.
  // hasDoctorSpeech is populated from the backend's speaker-role analysis.
  // For demo scenarios, treat as if doctor speech is always present.
  // For consultations where hasDoctorSpeech is not set (undefined/null — legacy or demo),
  // infer from documented clinical content: if chief complaint or assessment is present,
  // treat as if a doctor was involved (conservative, avoids false AWAITING CLINICIAN state).
  const hasDoctorSpeech =
    consultation.isDemo
      ? true
      : consultation.hasDoctorSpeech !== undefined && consultation.hasDoctorSpeech !== null
      ? Boolean(consultation.hasDoctorSpeech)
      : hasDocumentedClinicalContent; // legacy fallback: infer from content

  // ── 3a. Prescription state machine ───────────────────────────────────────
  const rxRows = consultation.clinicalNote?.prescription || [];
  const resolvedIntent =
    rxRows.length > 0
      ? PRESCRIPTION_INTENT.PRESCRIBED
      : consultation.prescriptionIntent
      ? consultation.prescriptionIntent
      : consultation.noMedicationPrescribed
      ? PRESCRIPTION_INTENT.NO_MEDICATION_PRESCRIBED
      : undefined;

  if (hasDoctorSpeech) {
    if (resolvedIntent === PRESCRIPTION_INTENT.NO_MEDICATION_PRESCRIBED && rxRows.length === 0) {
      // Explicit doctor decision that no medication is prescribed — empty list is valid.
    } else if (resolvedIntent === PRESCRIPTION_INTENT.NOT_YET_DOCUMENTED && rxRows.length === 0) {
      // Doctor spoke, but neither prescribed medication nor explicitly stated no medication is needed.
      issues.push(
        'Prescription decision is not yet documented. Confirm medications or document that no medication is prescribed.'
      );
    } else {
      // PRESCRIBED (or legacy rows): validate all medication fields.
      rxRows.forEach((row, idx) => {
        const medName = (row.medicine || '').trim();
        const label = medName || `Medication #${idx + 1}`;

        if (!medName) {
          issues.push(`Medication #${idx + 1}: Medicine name is missing.`);
        }
        if (!(row.dosage || '').trim()) {
          issues.push(`${label}: Dosage is missing.`);
        }
        if (!(row.frequency || '').trim()) {
          issues.push(`${label}: Frequency is missing.`);
        }
        if (!(row.duration || '').trim() || row.uncertain) {
          issues.push(`${label}: Duration is incomplete or marked uncertain.`);
        }
      });
    }
  }
  // No doctor speech — prescription is NOT_YET_DOCUMENTED and handled by awaiting-clinician below.

  // ── 3b. Missing fields reported by backend validation engine ─────────────
  // Filter out prescription sub-fields (handled above) and contextualise by speaker role.
  if (Array.isArray(consultation.missingFields)) {
    consultation.missingFields.forEach((field) => {
      if (field.startsWith('prescription[')) return; // handled per-row above
      if (
        field === 'prescription' &&
        (resolvedIntent === PRESCRIPTION_INTENT.NO_MEDICATION_PRESCRIBED ||
          resolvedIntent === PRESCRIPTION_INTENT.NOT_YET_DOCUMENTED)
      ) {
        return; // handled explicitly via prescriptionIntent above
      }

      const fieldLabel = field.replace(/_/g, ' ');

      if (!hasDoctorSpeech) {
        // Patient-only consultation — missing clinical fields are expected, not errors yet.
        // We surface a single consolidated awaiting-clinician message below instead.
        return;
      }

      issues.push(`Missing field: ${fieldLabel}`);
    });
  }

  // ── 3c. Unassigned (UNKNOWN) speaker statements ───────────────────────────
  const unassignedFlags = Array.isArray(consultation.unassignedClinicalFlags)
    ? consultation.unassignedClinicalFlags
    : [];
  if (unassignedFlags.length > 0) {
    issues.push(
      `Clinical instructions are awaiting speaker verification (${unassignedFlags.length} unassigned statement${unassignedFlags.length === 1 ? '' : 's'}).`
    );
  }

  // ── 3d. Awaiting clinician message (patient-only / unattributed consultations) ──
  const isAwaitingClinician =
    !hasDoctorSpeech &&
    !consultation.isDemo &&
    consultation.extractionStatus === 'COMPLETED';

  if (isAwaitingClinician && unassignedFlags.length === 0) {
    issues.push(
      'Patient complaint captured. Awaiting clinician assessment and care instructions.'
    );
  }

  // ── 3d. Chief complaint / assessment presence ─────────────────────────────
  // Only flag this when doctor was expected to have assessed (doctor speech present).
  if (hasDoctorSpeech && !hasDocumentedClinicalContent) {
    issues.push('Chief complaint or clinical assessment is missing.');
  }

  // ── 3e. Patient summary presence & non-placeholder check ───────────────────
  if (hasDoctorSpeech && consultation.patientSummary !== undefined) {
    const localizedText = (consultation.patientSummary?.localizedText || '').trim();
    const englishText = (consultation.patientSummary?.englishText || '').trim();
    if (!localizedText || GENERIC_SUMMARY_PLACEHOLDERS.has(localizedText.toLowerCase())) {
      issues.push(
        'Patient explanation is missing. Complete or edit the patient-facing summary before approval.'
      );
    }
    if (!englishText || GENERIC_SUMMARY_PLACEHOLDERS.has(englishText.toLowerCase())) {
      issues.push(
        'English reference summary is missing. Complete or edit the English reference before approval.'
      );
    }
  }

  // ── 3f. Low confidence / ambiguous fields ─────────────────────────────────
  if (Array.isArray(consultation.lowConfidenceFields)) {
    consultation.lowConfidenceFields.forEach((field) => {
      if (!field.startsWith('prescription[')) {
        issues.push(`Ambiguous or unverified: ${field.replace(/_/g, ' ')}`);
      }
    });
  }

  // ── 3f. Noise and clarification warnings ─────────────────────────────────
  if (consultation.noiseWarning) {
    issues.push(consultation.noiseWarning);
  }
  if (consultation.clarificationRequired && !consultation.noiseWarning) {
    issues.push('One or more clinical fields require clinician verification before approval.');
  }

  // ── 3g. Prior extraction failure (manual editing in progress) ────────────
  if (isExplicitFailed && issues.length > 0) {
    issues.unshift('Clinical extraction previously failed. Please verify all manual entries.');
  }

  // ── 4. Evaluate Needs Review vs Verified ─────────────────────────────────
  const hasMissing = issues.some(
    (item) =>
      item.toLowerCase().includes('missing') ||
      item.toLowerCase().includes('awaiting clinician')
  );

  if (issues.length > 0) {
    let badge = 'NEEDS_REVIEW';
    let title = 'Clarification Required Before Approval';

    if (isAwaitingClinician) {
      badge = 'AWAITING CLINICIAN';
      title = 'Awaiting Clinician Assessment';
    } else if (hasMissing) {
      badge = 'MISSING';
      title = 'Critical Information Missing';
    }

    return {
      status: VERIFICATION_STATUS.NEEDS_REVIEW,
      badge,
      title,
      description:
        isAwaitingClinician
          ? 'Patient complaint has been captured. The clinician has not yet provided an assessment, prescription or care instructions.'
          : (consultation.noiseWarning ||
            'One or more clinical fields require clinician verification before approval.'),
      issues,
      canApprove: false,
      isAwaitingClinician,
    };
  }

  // ── 5. All Verified ───────────────────────────────────────────────────────
  // An empty prescription list is valid when:
  //   (a) no_medication_prescribed is true (doctor assessed, chose no meds), OR
  //   (b) chief complaint / assessment is documented without prescriptions.
  return {
    status: VERIFICATION_STATUS.VERIFIED,
    badge: 'VERIFIED',
    title: 'All Critical Fields Verified',
    description: 'No incomplete medication durations or critical ambiguities detected.',
    issues: [],
    canApprove: true,
    isAwaitingClinician: false,
  };
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function _notAssessedState(description) {
  return {
    status: VERIFICATION_STATUS.NOT_ASSESSED,
    badge: 'NOT ASSESSED',
    title: 'Clinical Assessment Pending',
    description,
    issues: ['No clinical extraction or validation has taken place.'],
    canApprove: false,
    isAwaitingClinician: false,
  };
}
