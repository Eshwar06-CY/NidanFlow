import test from 'node:test';
import assert from 'node:assert/strict';
import { buildStructuredPatientCareSummary } from './patientCareSharing.js';

test('1. Builds Kannada live consultation WhatsApp summary with AI and Clinician-Entered Rx', () => {
  const text = buildStructuredPatientCareSummary({
    id: 'cons-1',
    title: 'Live Ambient Consultation',
    clinicalNote: {
      chiefComplaint: 'Stomach burning',
      assessment: 'Mild gastritis',
      prescription: [
        {
          medicine: 'Pantoprazole',
          dosage: '40 mg',
          frequency: 'Once daily',
          duration: '7 days',
          entrySource: 'AI_EXTRACTED',
        },
        {
          medicine: 'Dolo 650',
          dosage: '650 mg',
          frequency: 'SOS',
          duration: '3 days',
          entrySource: 'CLINICIAN_ENTERED',
        },
      ],
    },
    patientSummary: {
      language: 'kn',
      localizedText: 'ಊಟಕ್ಕೆ ಮುಂಚೆ ಪ್ಯಾಂಟೊಪ್ರಜೋಲ್ ತೆಗೆದುಕೊಳ್ಳಿ.',
      englishText: 'Take Pantoprazole before breakfast.',
    },
  });

  assert.ok(text.includes('*NidanFlow — Approved Patient Care Summary*'));
  assert.ok(text.includes('Complaint: Stomach burning'));
  assert.ok(text.includes('Assessment: Mild gastritis'));
  assert.ok(text.includes('Pantoprazole — Dosage: 40 mg | Frequency: Once daily | Duration: 7 days [AI-Extracted]'));
  assert.ok(text.includes('Dolo 650 — Dosage: 650 mg | Frequency: SOS | Duration: 3 days [Clinician-Entered]'));
  assert.ok(text.includes('*English Reference*'));
});

test('2. English consultation does not duplicate English Reference when identical to localizedText', () => {
  const text = buildStructuredPatientCareSummary({
    title: 'Live Consultation',
    clinicalNote: {
      chiefComplaint: 'Viral fever',
      assessment: 'Mild viral fever',
      prescription: [],
    },
    prescriptionIntent: 'NO_MEDICATION_PRESCRIBED',
    patientSummary: {
      language: 'en',
      localizedText: 'Rest and drink warm fluids.',
      englishText: 'Rest and drink warm fluids.',
    },
  });

  assert.ok(text.includes('Rest and drink warm fluids.'));
  assert.ok(!text.includes('*English Reference*'));
  assert.ok(text.includes('No medication prescribed (explicit clinician decision).'));
});

test('3. Hindi consultation preserves Hindi summary and omits unprovided precautions/advice', () => {
  const text = buildStructuredPatientCareSummary({
    title: 'Live Hindi Consultation',
    clinicalNote: {
      chiefComplaint: 'Fever',
      assessment: 'Viral URI',
      prescription: [],
    },
    patientSummary: {
      language: 'hi',
      localizedText: 'आराम करें और गुनगुना पानी पिएं।',
      englishText: 'Take rest and drink lukewarm water.',
    },
  });

  assert.ok(text.includes('Language: Hindi'));
  assert.ok(text.includes('आराम करें और गुनगुना पानी पिएं।'));
  assert.ok(!text.includes('*3. Diet & Lifestyle Advice*'));
  assert.ok(!text.includes('*4. Precautions*'));
});
