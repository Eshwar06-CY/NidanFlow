const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

/**
 * Fetch the backend API health status.
 */
export async function checkBackendHealth() {
  const response = await fetch(`${API_BASE_URL}/api/health`, {
    headers: { Accept: 'application/json' },
  });

  if (!response.ok) {
    throw new Error(`Health check failed with status ${response.status}`);
  }

  return response.json();
}

/**
 * Fetch provider readiness (Sarvam STT/TTS & Gemini) without exposing secrets.
 */
export async function fetchProviderStatus() {
  const response = await fetch(`${API_BASE_URL}/api/status`, {
    headers: { Accept: 'application/json' },
  });

  if (!response.ok) {
    throw new Error(`Provider status check failed with status ${response.status}`);
  }

  return response.json();
}
