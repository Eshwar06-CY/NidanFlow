const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || '').replace(/\/$/, '');

// Access token is kept strictly in memory (never localStorage or sessionStorage).
let inMemoryAccessToken = '';

export function getAccessToken() {
  return inMemoryAccessToken;
}

export function setAccessToken(token) {
  inMemoryAccessToken = token || '';
}

export function clearAccessToken() {
  inMemoryAccessToken = '';
}

async function parseJsonSafe(response) {
  return response.json().catch(() => ({}));
}

export async function registerClinic({
  clinicName,
  adminName,
  email,
  phone,
  password,
  termsAccepted,
}) {
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    credentials: 'include',
    body: JSON.stringify({
      clinic_name: clinicName,
      admin_name: adminName,
      email,
      phone,
      password,
      terms_accepted: Boolean(termsAccepted),
    }),
  });
  const data = await parseJsonSafe(response);
  if (!response.ok) {
    throw new Error(data.detail || `Registration failed (HTTP ${response.status})`);
  }
  return data;
}

export async function loginClinic({ email, password, rememberMe = false }) {
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    credentials: 'include',
    body: JSON.stringify({
      email,
      password,
      remember_me: Boolean(rememberMe),
    }),
  });
  const data = await parseJsonSafe(response);
  if (!response.ok) {
    throw new Error(data.detail || `Sign-in failed (HTTP ${response.status})`);
  }
  setAccessToken(data.access_token);
  return data;
}

export async function refreshAuthSession() {
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'X-Requested-With': 'XMLHttpRequest',
    },
    credentials: 'include',
  });
  const data = await parseJsonSafe(response);
  if (!response.ok) {
    clearAccessToken();
    throw new Error(data.detail || `Session refresh failed (HTTP ${response.status})`);
  }
  setAccessToken(data.access_token);
  return data;
}

export async function fetchCurrentIdentity(clinicId = '') {
  const token = getAccessToken();
  if (!token) {
    throw new Error('No active access token.');
  }
  const headers = {
    Accept: 'application/json',
    Authorization: `Bearer ${token}`,
  };
  if (clinicId) {
    headers['X-Clinic-Id'] = clinicId;
  }

  let response = await fetch(`${API_BASE_URL}/api/v1/auth/me`, {
    headers,
    credentials: 'include',
  });

  if (response.status === 401) {
    const refreshed = await refreshAuthSession();
    headers.Authorization = `Bearer ${refreshed.access_token}`;
    response = await fetch(`${API_BASE_URL}/api/v1/auth/me`, {
      headers,
      credentials: 'include',
    });
  }

  const data = await parseJsonSafe(response);
  if (!response.ok) {
    throw new Error(data.detail || `Failed to load identity (HTTP ${response.status})`);
  }
  return data;
}

export async function logoutClinic({ revokeAllSessions = false } = {}) {
  const token = getAccessToken();
  try {
    if (token) {
      await fetch(`${API_BASE_URL}/api/v1/auth/logout`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          Authorization: `Bearer ${token}`,
          'X-Requested-With': 'XMLHttpRequest',
        },
        credentials: 'include',
        body: JSON.stringify({ revoke_all_sessions: Boolean(revokeAllSessions) }),
      });
    }
  } finally {
    clearAccessToken();
  }
}

export async function forgotPassword(email) {
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/forgot-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ email }),
  });
  const data = await parseJsonSafe(response);
  if (!response.ok) {
    throw new Error(data.detail || `Request failed (HTTP ${response.status})`);
  }
  return data;
}

export async function resetPassword({ token, newPassword }) {
  const response = await fetch(`${API_BASE_URL}/api/v1/auth/reset-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ token, new_password: newPassword }),
  });
  const data = await parseJsonSafe(response);
  if (!response.ok) {
    throw new Error(data.detail || `Password reset failed (HTTP ${response.status})`);
  }
  return data;
}

/**
 * Execute an authenticated API request with in-memory Bearer token, optional
 * `X-Clinic-Id` header, `credentials: 'include'`, and a single refresh retry on 401.
 * Throws an Error with `.status` on non-2xx responses.
 */
export async function authenticatedFetch(path, options = {}, clinicId = '') {
  const token = getAccessToken();
  if (!token) {
    const err = new Error('Authentication required. Please sign in to the Clinic Portal.');
    err.status = 401;
    throw err;
  }

  const headers = new Headers(options.headers || {});
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json');
  }
  headers.set('Authorization', `Bearer ${token}`);
  if (clinicId) {
    headers.set('X-Clinic-Id', clinicId);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const url = path.startsWith('http') ? path : `${API_BASE_URL}${path}`;
  let response = await fetch(url, {
    ...options,
    headers,
    credentials: 'include',
  });

  if (response.status === 401) {
    const refreshed = await refreshAuthSession();
    headers.set('Authorization', `Bearer ${refreshed.access_token}`);
    response = await fetch(url, {
      ...options,
      headers,
      credentials: 'include',
    });
  }

  return response;
}
