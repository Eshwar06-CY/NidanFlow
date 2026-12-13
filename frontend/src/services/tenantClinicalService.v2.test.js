import assert from 'node:assert/strict';
import test from 'node:test';

import {
  applyCorrectionCommand,
  approveConsultation,
  createCommunication,
  createReminder,
  getClinicalContentHash,
  interpretCorrectionCommand,
  listCommunications,
  listConsultations,
  synthesizeConsultation,
  transcribeCorrectionCommand,
  V2_CAPABILITY_STATUS,
} from '../services/tenantClinicalService.js';

function okJson(body, status = 200) {
  return async () => ({
    ok: true,
    status,
    json: async () => body,
  });
}

test('listConsultations calls GET /consultations with query params and clinicId', async () => {
  let captured = null;
  const resp = await listConsultations({
    clinicId: 'c1',
    status: 'APPROVED',
    patientId: 'p1',
    limit: 10,
    offset: 5,
    fetchImpl: async (url, opts, cid) => {
      captured = { url, method: opts.method, cid };
      return okJson({ items: [{ id: 'cons-1' }], total: 1, limit: 10, offset: 5 })();
    },
  });
  assert.equal(captured.method, 'GET');
  assert.equal(captured.cid, 'c1');
  assert.equal(
    captured.url,
    '/api/v2/clinics/current/consultations?limit=10&offset=5&status=APPROVED&patient_id=p1'
  );
  assert.equal(resp.items[0].id, 'cons-1');
});

test('getClinicalContentHash calls exact canonical hash route', async () => {
  let captured = null;
  const resp = await getClinicalContentHash({
    clinicId: 'c1',
    consultationId: 'cons-1',
    versionId: 'ver-1',
    fetchImpl: async (url, opts, cid) => {
      captured = { url, method: opts.method, cid };
      return okJson({
        consultation_id: 'cons-1',
        clinical_record_version_id: 'ver-1',
        version_number: 1,
        content_hash: 'a'.repeat(64),
        hash_algorithm: 'SHA-256',
      })();
    },
  });
  assert.equal(captured.url, '/api/v2/clinics/current/consultations/cons-1/clinical-records/ver-1/hash');
  assert.equal(captured.method, 'GET');
  assert.equal(captured.cid, 'c1');
  assert.equal(resp.content_hash.length, 64);
});

test('correction transcribe / interpret / apply honor exact backend contracts', async () => {
  let trUrl = '';
  let trBody = null;
  const blob = new Blob(['x'], { type: 'audio/webm' });
  await transcribeCorrectionCommand({
    clinicId: 'c1',
    consultationId: 'cons-1',
    audioBlob: blob,
    filename: 'cmd.webm',
    language: 'en',
    durationSeconds: 3,
    fetchImpl: async (url, opts, cid) => {
      trUrl = url;
      trBody = opts.body;
      assert.equal(cid, 'c1');
      return okJson({ command_text: 'Change duration to 5 days', detected_language: 'en', provider: 'sarvam' })();
    },
  });
  assert.equal(trUrl, '/api/v2/clinics/current/consultations/cons-1/correction/transcribe');
  assert.equal(trBody.get('language'), 'en');
  assert.equal(trBody.get('duration_seconds'), '3');

  let interpBody = null;
  await interpretCorrectionCommand({
    clinicId: 'c1',
    consultationId: 'cons-1',
    clinicalRecordVersionId: 'ver-1',
    commandText: 'Change duration to 5 days',
    fetchImpl: async (url, opts, cid) => {
      assert.equal(url, '/api/v2/clinics/current/consultations/cons-1/correction/interpret');
      assert.equal(cid, 'c1');
      interpBody = JSON.parse(opts.body);
      return okJson({
        consultation_id: 'cons-1',
        clinical_record_version_id: 'ver-1',
        correction_event_id: 'ev-1',
        command: { action: 'UPDATE', target_field: 'follow_up', proposed_value: '5 days' },
        clinical_note_unchanged: true,
      })();
    },
  });
  assert.deepEqual(interpBody, {
    clinical_record_version_id: 'ver-1',
    command_text: 'Change duration to 5 days',
  });

  // apply must reject when clinicianConfirmed is false
  await assert.rejects(
    () =>
      applyCorrectionCommand({
        clinicId: 'c1',
        consultationId: 'cons-1',
        originalRecordVersionId: 'ver-1',
        command: { action: 'UPDATE', target_field: 'follow_up', proposed_value: '5 days' },
        clinicianConfirmed: false,
      }),
    (err) => err.status === 400
  );

  let applyBody = null;
  const applyResp = await applyCorrectionCommand({
    clinicId: 'c1',
    consultationId: 'cons-1',
    originalRecordVersionId: 'ver-1',
    command: { action: 'UPDATE', target_field: 'follow_up', proposed_value: '5 days' },
    clinicianConfirmed: true,
    commandReference: 'cmd-1',
    fetchImpl: async (url, opts, cid) => {
      assert.equal(url, '/api/v2/clinics/current/consultations/cons-1/correction/apply');
      assert.equal(cid, 'c1');
      applyBody = JSON.parse(opts.body);
      return okJson({ updated_record_version_id: 'ver-2', version_number: 2, content_hash: 'b'.repeat(64) })();
    },
  });
  assert.equal(applyBody.clinician_confirmed, true);
  assert.equal(applyBody.original_record_version_id, 'ver-1');
  assert.equal(applyResp.version_number, 2);
});

test('approveConsultation sends server hash and surfaces errors', async () => {
  let payload = null;
  const ok = await approveConsultation({
    clinicId: 'c1',
    consultationId: 'cons-1',
    clinicalRecordVersionId: 'ver-2',
    contentHash: 'b'.repeat(64),
    fetchImpl: async (url, opts, cid) => {
      assert.equal(url, '/api/v2/clinics/current/consultations/cons-1/approve');
      assert.equal(cid, 'c1');
      payload = JSON.parse(opts.body);
      return okJson({ approval_id: 'app-1', approval_status: 'APPROVED', content_hash: 'b'.repeat(64) })();
    },
  });
  assert.deepEqual(payload, {
    clinical_record_version_id: 'ver-2',
    content_hash: 'b'.repeat(64),
  });
  assert.equal(ok.approval_status, 'APPROVED');

  await assert.rejects(
    () =>
      approveConsultation({
        clinicId: 'c1',
        consultationId: 'cons-1',
        clinicalRecordVersionId: 'ver-2',
        contentHash: 'stale',
        fetchImpl: async () => ({
          ok: false,
          status: 409,
          json: async () => ({ detail: 'Canonical content hash mismatch.' }),
        }),
      }),
    (err) => err.status === 409 && /hash mismatch/i.test(err.message)
  );
});

test('synthesizeConsultation blocks synthesis before approval and succeeds after', async () => {
  let called = false;
  await assert.rejects(
    () =>
      synthesizeConsultation({
        clinicId: 'c1',
        consultationId: 'cons-1',
        clinicalRecordVersionId: 'ver-2',
        consentToken: 'tok-1',
        text: 'Take medicine after food.',
        isApproved: false,
        fetchImpl: async () => {
          called = true;
          throw new Error('should not be called');
        },
      }),
    (err) => err.status === 403
  );
  assert.equal(called, false);

  const synth = await synthesizeConsultation({
    clinicId: 'c1',
    consultationId: 'cons-1',
    clinicalRecordVersionId: 'ver-2',
    consentToken: 'tok-1',
    text: 'Take medicine after food.',
    languageCode: 'kn-IN',
    speaker: 'anushka',
    isApproved: true,
    fetchImpl: async (url, opts, cid) => {
      assert.equal(url, '/api/v2/clinics/current/consultations/cons-1/synthesize');
      assert.equal(cid, 'c1');
      assert.equal(JSON.parse(opts.body).language_code, 'kn-IN');
      return okJson({ artifact_id: 'art-1', provider: 'sarvam', fallback_recommended: false })();
    },
  });
  assert.equal(synth.artifact_id, 'art-1');
});

test('communications and reminder helpers match backend contracts', async () => {
  await createCommunication({
    clinicId: 'c1',
    consultationId: 'cons-1',
    clinicalRecordVersionId: 'ver-2',
    consentToken: 'ct-1',
    communicationChannel: 'WHATSAPP',
    languageCode: 'kn',
    recipientType: 'PATIENT',
    fetchImpl: async (url, opts, cid) => {
      assert.equal(url, '/api/v2/clinics/current/consultations/cons-1/communications');
      assert.equal(cid, 'c1');
      assert.equal(JSON.parse(opts.body).communication_channel, 'WHATSAPP');
      return okJson({ id: 'comm-1', status: 'HANDOFF_INITIATED' })();
    },
  });

  const comms = await listCommunications({
    clinicId: 'c1',
    consultationId: 'cons-1',
    fetchImpl: async (url, opts, cid) => {
      assert.equal(url, '/api/v2/clinics/current/consultations/cons-1/communications');
      assert.equal(opts.method, 'GET');
      assert.equal(cid, 'c1');
      return okJson([{ id: 'comm-1' }])();
    },
  });
  assert.equal(comms.length, 1);

  const rem = await createReminder({
    clinicId: 'c1',
    consultationId: 'cons-1',
    clinicalRecordVersionId: 'ver-2',
    reminderType: 'MEDICATION',
    channel: 'PWA_PUSH',
    title: 'Pantoprazole 40mg',
    scheduleText: 'Once daily',
    idempotencyKey: 'rem-1',
    fetchImpl: async (url, opts, cid) => {
      assert.equal(url, '/api/v2/clinics/current/consultations/cons-1/reminders');
      assert.equal(cid, 'c1');
      assert.equal(JSON.parse(opts.body).idempotency_key, 'rem-1');
      return okJson({ id: 'rem-id-1', status: 'SCHEDULED' })();
    },
  });
  assert.equal(rem.status, 'SCHEDULED');
});

test('V2_CAPABILITY_STATUS accurately marks missing clinic reminder listing as false', () => {
  assert.equal(V2_CAPABILITY_STATUS.consultationListAll, true);
  assert.equal(V2_CAPABILITY_STATUS.corrections, true);
  assert.equal(V2_CAPABILITY_STATUS.approvalWithServerHash, true);
  assert.equal(V2_CAPABILITY_STATUS.synthesis, true);
  assert.equal(V2_CAPABILITY_STATUS.communicationPersistence, true);
  assert.equal(V2_CAPABILITY_STATUS.reminderCreate, true);
  assert.equal(V2_CAPABILITY_STATUS.reminderListClinic, false);
});
