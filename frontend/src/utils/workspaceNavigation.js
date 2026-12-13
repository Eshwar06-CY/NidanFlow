/**
 * Pure session-aware navigation helpers for Clinical Workspace entry points.
 * Never treats client-side token presence alone as proof of a valid session.
 */

export const ROUTES = {
  CLINIC_DASHBOARD: '/clinic/dashboard',
  CLINIC_LOGIN: '/clinic/login',
  CLINICAL_WORKSPACE: '/workspace',
};

/**
 * Resolve where "Open Clinical Workspace" should navigate by verifying the live
 * session (and attempting refresh if needed) via `verifyOrRefreshSession`.
 *
 * @param {object} params
 * @param {boolean} params.isAuthenticated - Current React auth state.
 * @param {() => Promise<boolean>} params.verifyOrRefreshSession - Verifies /auth/me (with refresh fallback) and clears state on failure.
 * @returns {Promise<string>} Target route path (`/clinic/dashboard` or `/clinic/login`).
 */
export async function resolveClinicalWorkspaceTarget({
  isAuthenticated,
  verifyOrRefreshSession,
}) {
  if (!isAuthenticated) {
    return ROUTES.CLINIC_LOGIN;
  }

  try {
    const valid = await verifyOrRefreshSession();
    return valid ? ROUTES.CLINIC_DASHBOARD : ROUTES.CLINIC_LOGIN;
  } catch {
    return ROUTES.CLINIC_LOGIN;
  }
}

/**
 * Determine route guard outcome for protected clinic routes (`/clinic/dashboard`).
 */
export function resolveProtectedClinicRoute({ isAuthenticated, isRestoring }) {
  if (isRestoring) return 'loading';
  if (!isAuthenticated) return ROUTES.CLINIC_LOGIN;
  return 'allow';
}

/**
 * Determine redirect target when visiting `/clinic/login`.
 */
export function resolveLoginPageRedirect({ isAuthenticated, isRestoring, fromPathname }) {
  if (isRestoring || !isAuthenticated) return null;
  if (fromPathname && fromPathname !== ROUTES.CLINIC_LOGIN) {
    return fromPathname;
  }
  return ROUTES.CLINIC_DASHBOARD;
}
