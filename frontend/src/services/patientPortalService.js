/**
 * Patient Continuity Portal API service & safe offline sync cache.
 *
 * Security rules:
 * - Uses separate patient JWT (`typ="patient_access"`) stored in memory + sessionStorage only.
 * - NEVER caches authentication tokens or passwords in the offline clinical cache.
 * - Clears offline authorized snapshot immediately on logout or 401/403 revocation.
 */
const PATIENT_API_BASE = '/api/v2/patient';
const TOKEN_STORAGE_KEY = 'nidanflow_patient_token';
const OFFLINE_CACHE_KEY = 'nidanflow_patient_sync_cache_v1';

export function getPatientToken() {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

export function setPatientToken(token) {
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage restriction
  }
}

export function clearPatientOfflineData() {
  setPatientToken('');
  try {
    localStorage.removeItem(OFFLINE_CACHE_KEY);
  } catch {
    // ignore
  }
}

export function saveAuthorizedOfflineSnapshot({ profile, consultations, reminders, syncedAt }) {
  try {
    const payload = {
      profile: profile || null,
      consultations: Array.isArray(consultations) ? consultations : [],
      reminders: Array.isArray(reminders) ? reminders : [],
      syncedAt: syncedAt || new Date().toISOString(),
    };
    localStorage.setItem(OFFLINE_CACHE_KEY, JSON.stringify(payload));
  } catch {
    // ignore quota errors
  }
}

export function readAuthorizedOfflineSnapshot() {
  try {
    const raw = localStorage.getItem(OFFLINE_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    return parsed;
  } catch {
    return null;
  }
}

function formatApiErrorDetail(detail, status) {
  if (typeof detail === 'string' && detail.trim()) {
    return detail.trim();
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const messages = detail
      .map((item) => {
        if (typeof item === 'string') return item.trim();
        if (item && typeof item === 'object') {
          const msg = item.msg || item.message;
          const loc = Array.isArray(item.loc)
            ? item.loc.filter((part) => part !== 'body').join('.')
            : '';
          if (msg) return loc ? `${loc}: ${msg}` : String(msg);
        }
        return '';
      })
      .filter(Boolean);
    if (messages.length > 0) {
      return messages.join(' ');
    }
  }
  if (detail && typeof detail === 'object') {
    const msg = detail.message || detail.msg;
    if (typeof msg === 'string' && msg.trim()) {
      return msg.trim();
    }
  }
  return `Request failed (${status})`;
}

async function patientFetch(path, options = {}, fetchImpl = fetch) {
  const token = getPatientToken();
  const headers = {
    'Content-Type': 'application/json',
    ...(options.headers || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const response = await fetchImpl(`${PATIENT_API_BASE}${path}`, {
    ...options,
    headers,
  });
  if (response.status === 401 || response.status === 403) {
    if (path !== '/auth/login' && path !== '/auth/register') {
      clearPatientOfflineData();
    }
  }
  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok) {
    const err = new Error(formatApiErrorDetail(body?.detail, response.status));
    err.status = response.status;
    throw err;
  }
  return body;
}

export async function loginPatient({ email, password }, fetchImpl = fetch) {
  const data = await patientFetch(
    '/auth/login',
    { method: 'POST', body: JSON.stringify({ email, password }) },
    fetchImpl
  );
  setPatientToken(data.access_token);
  return data;
}

export async function registerPatient(
  { patientReference, activationToken, email, password },
  fetchImpl = fetch
) {
  const trimmedRef = (patientReference || '').trim();
  const trimmedToken = (activationToken || '').trim();
  if (!trimmedToken) {
    const err = new Error('Activation token is required.');
    err.status = 400;
    throw err;
  }
  try {
    const data = await patientFetch(
      '/auth/register',
      {
        method: 'POST',
        body: JSON.stringify({
          patient_reference: trimmedRef,
          activation_token: trimmedToken,
          email,
          password,
        }),
      },
      fetchImpl
    );
    setPatientToken(data.access_token);
    return data;
  } catch (err) {
    if (err.status === 400 || err.status === 404) {
      const generic = new Error('Invalid or expired activation credentials.');
      generic.status = err.status;
      throw generic;
    }
    if (err.status === 409) {
      const generic = new Error('Unable to complete registration with the provided details.');
      generic.status = err.status;
      throw generic;
    }
    throw err;
  }
}

export async function syncPatientPortalData(fetchImpl = fetch) {
  const [profile, consultationsResp, remindersResp] = await Promise.all([
    patientFetch('/me', { method: 'GET' }, fetchImpl),
    patientFetch('/consultations', { method: 'GET' }, fetchImpl),
    patientFetch('/reminders', { method: 'GET' }, fetchImpl),
  ]);
  const snapshot = {
    profile,
    consultations: consultationsResp.items || [],
    reminders: remindersResp.items || [],
    syncedAt: consultationsResp.synced_at || remindersResp.synced_at || new Date().toISOString(),
  };
  saveAuthorizedOfflineSnapshot(snapshot);
  return snapshot;
}

export async function fetchPatientAudioBlob(
  { consultationId, artifactId },
  fetchImpl = fetch
) {
  const token = getPatientToken();
  const headers = {};
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const url = `${PATIENT_API_BASE}/consultations/${encodeURIComponent(
    consultationId
  )}/audio/${encodeURIComponent(artifactId)}`;
  const response = await fetchImpl(url, { method: 'GET', headers });
  if (response.status === 401 || response.status === 403) {
    clearPatientOfflineData();
  }
  if (!response.ok) {
    let body = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    const err = new Error(formatApiErrorDetail(body?.detail, response.status));
    err.status = response.status;
    throw err;
  }
  const blob = await response.blob();
  const contentType = response.headers?.get?.('content-type') || 'audio/wav';
  return { blob, contentType };
}
