import assert from 'node:assert/strict';
import test from 'node:test';

// Minimal Web Storage mock for Node test runner
function createMemoryStorage() {
  const store = new Map();
  return {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
  };
}

globalThis.sessionStorage = createMemoryStorage();
globalThis.localStorage = createMemoryStorage();

const {
  clearPatientOfflineData,
  fetchPatientAudioBlob,
  getPatientToken,
  loginPatient,
  registerPatient,
} = await import('./patientPortalService.js');

const { issuePatientActivationToken } = await import('./tenantClinicalService.js');

test('registerPatient rejects missing activationToken before calling fetch', async () => {
  clearPatientOfflineData();
  let called = false;
  await assert.rejects(
    () =>
      registerPatient(
        {
          patientReference: 'PAT-2026-0001',
          activationToken: '   ',
          email: 'pat@example.com',
          password: 'SafePassword123!',
        },
        async () => {
          called = true;
          throw new Error('should not be called');
        }
      ),
    (err) => err.status === 400 && /activation token is required/i.test(err.message)
  );
  assert.equal(called, false);
});

test('registerPatient sends activation_token and does not persist raw activation token', async () => {
  clearPatientOfflineData();
  const rawActivation = 'one-time-activation-secret-value-12345';
  let capturedUrl = '';
  let capturedBody = null;

  const result = await registerPatient(
    {
      patientReference: ' PAT-2026-0001 ',
      activationToken: ` ${rawActivation} `,
      email: 'pat@example.com',
      password: 'SafePassword123!',
    },
    async (url, opts) => {
      capturedUrl = url;
      capturedBody = JSON.parse(opts.body);
      return {
        ok: true,
        status: 201,
        json: async () => ({
          access_token: 'jwt-patient-session',
          patient: { patient_id: 'p1', patient_reference: 'PAT-2026-0001' },
        }),
      };
    }
  );

  assert.equal(capturedUrl, '/api/v2/patient/auth/register');
  assert.equal(capturedBody.patient_reference, 'PAT-2026-0001');
  assert.equal(capturedBody.activation_token, rawActivation);
  assert.equal(result.access_token, 'jwt-patient-session');
  assert.equal(getPatientToken(), 'jwt-patient-session');
  assert.equal(globalThis.sessionStorage.getItem('nidanflow_patient_token'), 'jwt-patient-session');
  assert.equal(globalThis.localStorage.getItem('nidanflow_patient_sync_cache_v1'), null);
});

test('registerPatient masks 400/404 with generic error to avoid patient-reference enumeration', async () => {
  clearPatientOfflineData();
  for (const status of [400, 404]) {
    await assert.rejects(
      () =>
        registerPatient(
          {
            patientReference: 'PAT-UNKNOWN-999',
            activationToken: 'invalid-token-1234567890',
            email: 'pat@example.com',
            password: 'SafePassword123!',
          },
          async () => ({
            ok: false,
            status,
            json: async () => ({ detail: 'Patient reference not found.' }),
          })
        ),
      (err) => err.status === status && err.message === 'Invalid or expired activation credentials.'
    );
  }
});

test('registerPatient masks 409 with generic error', async () => {
  clearPatientOfflineData();
  await assert.rejects(
    () =>
      registerPatient(
        {
          patientReference: 'PAT-2026-0001',
          activationToken: 'valid-looking-token-123456',
          email: 'pat@example.com',
          password: 'SafePassword123!',
        },
        async () => ({
          ok: false,
          status: 409,
          json: async () => ({ detail: 'An account already exists for this patient.' }),
        })
      ),
    (err) =>
      err.status === 409 &&
      err.message === 'Unable to complete registration with the provided details.'
  );
});

test('loginPatient continues to work without activation_token', async () => {
  clearPatientOfflineData();
  let body = null;
  await loginPatient(
    { email: 'pat@example.com', password: 'SafePassword123!' },
    async (url, opts) => {
      assert.equal(url, '/api/v2/patient/auth/login');
      body = JSON.parse(opts.body);
      return {
        ok: true,
        status: 200,
        json: async () => ({ access_token: 'login-jwt' }),
      };
    }
  );
  assert.deepEqual(body, { email: 'pat@example.com', password: 'SafePassword123!' });
  assert.equal(getPatientToken(), 'login-jwt');
});

test('issuePatientActivationToken calls authenticated clinic endpoint with patient_id and ttl_hours', async () => {
  let calledUrl = '';
  let calledClinic = '';
  let calledBody = null;
  const resp = await issuePatientActivationToken({
    clinicId: 'clinic-uuid-1',
    patientId: 'pat-uuid-1',
    ttlHours: 48,
    fetchImpl: async (url, opts, clinicId) => {
      calledUrl = url;
      calledClinic = clinicId;
      calledBody = JSON.parse(opts.body);
      return {
        ok: true,
        status: 201,
        json: async () => ({
          patient_id: 'pat-uuid-1',
          patient_reference: 'PAT-2026-0001',
          activation_token: 'fresh-token-abc',
          expires_at: '2026-12-15T10:00:00Z',
        }),
      };
    },
  });
  assert.equal(calledUrl, '/api/v2/clinics/current/patients/pat-uuid-1/activation-token');
  assert.equal(calledClinic, 'clinic-uuid-1');
  assert.deepEqual(calledBody, { ttl_hours: 48 });
  assert.equal(resp.activation_token, 'fresh-token-abc');
});

test('fetchPatientAudioBlob sends patient Bearer token and returns blob', async () => {
  clearPatientOfflineData();
  globalThis.sessionStorage.setItem('nidanflow_patient_token', 'pat-jwt-audio');
  let capturedUrl = '';
  let capturedAuth = '';
  const fakeBlob = new Blob(['wav-bytes'], { type: 'audio/wav' });
  const result = await fetchPatientAudioBlob(
    { consultationId: 'c1', artifactId: 'a1' },
    async (url, opts) => {
      capturedUrl = url;
      capturedAuth = opts.headers.Authorization;
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'audio/wav' },
        blob: async () => fakeBlob,
      };
    }
  );
  assert.equal(capturedUrl, '/api/v2/patient/consultations/c1/audio/a1');
  assert.equal(capturedAuth, 'Bearer pat-jwt-audio');
  assert.equal(result.contentType, 'audio/wav');
  assert.equal(result.blob, fakeBlob);
});

test('fetchPatientAudioBlob clears offline state on 401 and formats 404 errors', async () => {
  clearPatientOfflineData();
  globalThis.sessionStorage.setItem('nidanflow_patient_token', 'expired-jwt');
  globalThis.localStorage.setItem('nidanflow_patient_sync_cache_v1', '{"ok":true}');

  await assert.rejects(
    () =>
      fetchPatientAudioBlob({ consultationId: 'c1', artifactId: 'a1' }, async () => ({
        ok: false,
        status: 401,
        json: async () => ({ detail: 'Invalid or expired patient session.' }),
      })),
    (err) => err.status === 401
  );
  assert.equal(getPatientToken(), '');
  assert.equal(globalThis.localStorage.getItem('nidanflow_patient_sync_cache_v1'), null);

  await assert.rejects(
    () =>
      fetchPatientAudioBlob({ consultationId: 'c1', artifactId: 'missing' }, async () => ({
        ok: false,
        status: 404,
        json: async () => ({ detail: 'Audio file is unavailable.' }),
      })),
    (err) => err.status === 404 && err.message === 'Audio file is unavailable.'
  );
});

test('registerPatient and loginPatient format FastAPI 422 array errors cleanly (never [object Object])', async () => {
  clearPatientOfflineData();
  await assert.rejects(
    () =>
      registerPatient(
        {
          patientReference: 'PAT-2026-0001',
          activationToken: 'short',
          email: 'pat@example.com',
          password: 'SafePassword123!',
        },
        async () => ({
          ok: false,
          status: 422,
          json: async () => ({
            detail: [
              {
                type: 'string_too_short',
                loc: ['body', 'activation_token'],
                msg: 'String should have at least 16 characters',
                input: 'short',
              },
            ],
          }),
        })
      ),
    (err) => {
      assert.equal(err.status, 422);
      assert.doesNotMatch(err.message, /\[object Object\]/);
      assert.match(err.message, /activation_token: String should have at least 16 characters/);
      return true;
    }
  );
});

test('patientFetch handles plain object detail without rendering [object Object]', async () => {
  clearPatientOfflineData();
  await assert.rejects(
    () =>
      loginPatient(
        { email: 'pat@example.com', password: 'wrong' },
        async () => ({
          ok: false,
          status: 401,
          json: async () => ({ detail: { message: 'Invalid email or password.' } }),
        })
      ),
    (err) => {
      assert.equal(err.status, 401);
      assert.equal(err.message, 'Invalid email or password.');
      return true;
    }
  );
});
