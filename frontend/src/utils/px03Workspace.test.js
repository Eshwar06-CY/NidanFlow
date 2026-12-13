import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  V2_CAPABILITY_STATUS,
  V2_CLINICAL_BASE,
  createTenantConsultation,
  extractTenantClinicalRecord,
  getTenantConsultationBundle,
  getTenantTranscriptionStatus,
  recordTenantConsent,
  registerClinicPatient,
  saveTenantSpeakerMapping,
  searchClinicPatients,
  submitTenantTranscription,
} from '../services/tenantClinicalService.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC_ROOT = path.resolve(__dirname, '..');

function makeMockFetch(status = 200, jsonBody = {}) {
  const calls = [];
  const fn = async (url, options = {}, clinicId = '') => {
    calls.push({ url, options, clinicId });
    return {
      ok: status >= 200 && status < 300,
      status,
      json: async () => jsonBody,
    };
  };
  return { fn, calls };
}

test('1. searchClinicPatients calls V2 GET /patients with clinicId and query params', async () => {
  const { fn, calls } = makeMockFetch(200, { items: [], total: 0, limit: 15, offset: 0 });
  await searchClinicPatients({ clinicId: 'clinic-1', query: 'Asha', limit: 15, offset: 0, fetchImpl: fn });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].clinicId, 'clinic-1');
  assert.equal(calls[0].url, `${V2_CLINICAL_BASE}/patients?q=Asha&limit=15&offset=0`);
  assert.equal(calls[0].options.method, 'GET');
});

test('2. registerClinicPatient sends only full_name, preferred_language, optional phone (no DOB or sex)', async () => {
  const { fn, calls } = makeMockFetch(201, { patient_id: 'pat-1' });
  await registerClinicPatient({
    clinicId: 'clinic-1',
    fullName: '  Test Walk-In  ',
    preferredLanguage: 'kn',
    phone: '+919900000001',
    fetchImpl: fn,
  });
  const body = JSON.parse(calls[0].options.body);
  assert.deepEqual(body, {
    full_name: 'Test Walk-In',
    preferred_language: 'kn',
    phone: '+919900000001',
  });
  assert.equal('date_of_birth' in body, false);
  assert.equal('sex' in body, false);
});

test('3. createTenantConsultation and getTenantConsultationBundle use server-issued V2 routes', async () => {
  const createMock = makeMockFetch(201, { id: 'cons-uuid-1' });
  await createTenantConsultation({ clinicId: 'c1', patientId: 'pat-1', fetchImpl: createMock.fn });
  assert.equal(createMock.calls[0].url, `${V2_CLINICAL_BASE}/consultations`);
  assert.deepEqual(JSON.parse(createMock.calls[0].options.body), {
    patient_id: 'pat-1',
    consultation_type: 'OPD',
  });

  const getMock = makeMockFetch(200, { consultation: { id: 'cons-uuid-1' } });
  await getTenantConsultationBundle({ clinicId: 'c1', consultationId: 'cons-uuid-1', fetchImpl: getMock.fn });
  assert.equal(getMock.calls[0].url, `${V2_CLINICAL_BASE}/consultations/cons-uuid-1`);
});

test('4. getTenantTranscriptionStatus sends consent token in X-Consent-Token header, never query string', async () => {
  const { fn, calls } = makeMockFetch(200, { status: 'completed', segments: [] });
  await getTenantTranscriptionStatus({
    clinicId: 'c1',
    consultationId: 'cons-1',
    jobId: 'job-1',
    consentToken: 'secret-consent-tok',
    fetchImpl: fn,
  });
  assert.equal(calls[0].url, `${V2_CLINICAL_BASE}/consultations/cons-1/transcribe/job-1`);
  assert.equal(calls[0].url.includes('consent_token'), false);
  assert.equal(calls[0].options.headers['X-Consent-Token'], 'secret-consent-tok');
});

test('5. Consent, transcription submit, speaker mapping, and extraction target V2 endpoints only', async () => {
  const cMock = makeMockFetch(200, { decision: 'GRANTED', consent_token: 'tok' });
  await recordTenantConsent({ clinicId: 'c1', consultationId: 'cons-1', fetchImpl: cMock.fn });
  assert.equal(cMock.calls[0].url, `${V2_CLINICAL_BASE}/consultations/cons-1/consent`);

  const tMock = makeMockFetch(200, { status: 'completed' });
  const blob = new Blob(['audio'], { type: 'audio/wav' });
  await submitTenantTranscription({
    clinicId: 'c1',
    consultationId: 'cons-1',
    consentToken: 'tok',
    audioBlob: blob,
    durationSeconds: 10,
    fetchImpl: tMock.fn,
  });
  assert.equal(tMock.calls[0].url, `${V2_CLINICAL_BASE}/consultations/cons-1/transcribe`);
  assert.ok(tMock.calls[0].options.body instanceof FormData);

  const mMock = makeMockFetch(200, { confirmed: true });
  await saveTenantSpeakerMapping({
    clinicId: 'c1',
    consultationId: 'cons-1',
    consentToken: 'tok',
    mappings: [{ speaker_id: 'Speaker 00', assigned_role: 'DOCTOR' }],
    clinicianConfirmed: true,
    fetchImpl: mMock.fn,
  });
  assert.equal(mMock.calls[0].url, `${V2_CLINICAL_BASE}/consultations/cons-1/speaker-mapping`);

  const eMock = makeMockFetch(200, { clinical_record_version_id: 'ver-1' });
  await extractTenantClinicalRecord({
    clinicId: 'c1',
    consultationId: 'cons-1',
    consentToken: 'tok',
    languagePreference: 'kn',
    fetchImpl: eMock.fn,
  });
  assert.equal(eMock.calls[0].url, `${V2_CLINICAL_BASE}/consultations/cons-1/extract`);
});

test('6. tenantClinicalService surfaces HTTP errors with status code', async () => {
  const { fn } = makeMockFetch(409, { detail: 'Speaker mapping changed during extraction.' });
  await assert.rejects(
    () =>
      extractTenantClinicalRecord({
        clinicId: 'c1',
        consultationId: 'cons-1',
        consentToken: 'tok',
        fetchImpl: fn,
      }),
    (err) => err.status === 409 && /Speaker mapping changed/.test(err.message)
  );
});

test('7. DashboardPage Live Mode does not import legacy consultationService or generate client live-* IDs', () => {
  const dashSrc = fs.readFileSync(path.join(SRC_ROOT, 'pages/DashboardPage.jsx'), 'utf8');
  assert.doesNotMatch(dashSrc, /services\/consultationService/);
  assert.doesNotMatch(dashSrc, /createLiveConsultationDraft/);
  assert.doesNotMatch(dashSrc, /live-\$\{Date\.now\(\)\}/);
  assert.match(dashSrc, /services\/tenantClinicalService/);
  assert.match(dashSrc, /Demo Mode \(Isolated\)/);
  assert.match(dashSrc, /getClinicalContentHash/);
  assert.match(dashSrc, /approveConsultation/);
});

test('8. V2 capability flags honestly declare implemented vs missing APIs', () => {
  assert.equal(V2_CAPABILITY_STATUS.patientRegistry, true);
  assert.equal(V2_CAPABILITY_STATUS.consultationCreate, true);
  assert.equal(V2_CAPABILITY_STATUS.consultationListAll, true);
  assert.equal(V2_CAPABILITY_STATUS.corrections, true);
  assert.equal(V2_CAPABILITY_STATUS.approvalWithServerHash, true);
  assert.equal(V2_CAPABILITY_STATUS.synthesis, true);
  assert.equal(V2_CAPABILITY_STATUS.communicationPersistence, true);
  assert.equal(V2_CAPABILITY_STATUS.reminderCreate, true);
  assert.equal(V2_CAPABILITY_STATUS.reminderListClinic, false);
});
