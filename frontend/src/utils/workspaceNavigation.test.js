import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  ROUTES,
  resolveClinicalWorkspaceTarget,
  resolveLoginPageRedirect,
  resolveProtectedClinicRoute,
} from './workspaceNavigation.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC_ROOT = path.resolve(__dirname, '..');

test('1. Authenticated homepage navigation with valid session routes to /clinic/dashboard', async () => {
  let verifiedCalls = 0;
  const target = await resolveClinicalWorkspaceTarget({
    isAuthenticated: true,
    verifyOrRefreshSession: async () => {
      verifiedCalls += 1;
      return true;
    },
  });
  assert.equal(verifiedCalls, 1);
  assert.equal(target, ROUTES.CLINIC_DASHBOARD);
});

test('2. Unauthenticated homepage navigation routes to /clinic/login without trusting empty state', async () => {
  let verifiedCalls = 0;
  const target = await resolveClinicalWorkspaceTarget({
    isAuthenticated: false,
    verifyOrRefreshSession: async () => {
      verifiedCalls += 1;
      return true;
    },
  });
  assert.equal(verifiedCalls, 0);
  assert.equal(target, ROUTES.CLINIC_LOGIN);
});

test('3. Expired access token with successful refresh routes to /clinic/dashboard', async () => {
  // Simulates AuthContext.verifyOrRefreshSession: /auth/me 401 -> refreshAuthSession 200 -> /auth/me 200
  let step = 0;
  const verifyWithRefresh = async () => {
    step += 1; // 401 on expired token, then refresh succeeds
    const refreshedOk = true;
    return refreshedOk;
  };
  const target = await resolveClinicalWorkspaceTarget({
    isAuthenticated: true,
    verifyOrRefreshSession: verifyWithRefresh,
  });
  assert.equal(step, 1);
  assert.equal(target, ROUTES.CLINIC_DASHBOARD);
});

test('4. Expired access token with failed refresh clears state and routes to /clinic/login', async () => {
  let cleared = false;
  const verifyWithFailedRefresh = async () => {
    cleared = true;
    return false;
  };
  const target = await resolveClinicalWorkspaceTarget({
    isAuthenticated: true,
    verifyOrRefreshSession: verifyWithFailedRefresh,
  });
  assert.equal(cleared, true);
  assert.equal(target, ROUTES.CLINIC_LOGIN);

  // Also handles thrown refresh error cleanly
  const targetOnThrow = await resolveClinicalWorkspaceTarget({
    isAuthenticated: true,
    verifyOrRefreshSession: async () => {
      throw new Error('Refresh expired');
    },
  });
  assert.equal(targetOnThrow, ROUTES.CLINIC_LOGIN);
});

test('5. Login page redirects authenticated users to /clinic/dashboard or requested from path', () => {
  assert.equal(
    resolveLoginPageRedirect({ isAuthenticated: false, isRestoring: false }),
    null
  );
  assert.equal(
    resolveLoginPageRedirect({ isAuthenticated: true, isRestoring: true }),
    null
  );
  assert.equal(
    resolveLoginPageRedirect({ isAuthenticated: true, isRestoring: false }),
    ROUTES.CLINIC_DASHBOARD
  );
  assert.equal(
    resolveLoginPageRedirect({
      isAuthenticated: true,
      isRestoring: false,
      fromPathname: ROUTES.CLINIC_LOGIN,
    }),
    ROUTES.CLINIC_DASHBOARD
  );
});

test('6. Protected clinic dashboard route denies unauthenticated users and waits while restoring', () => {
  assert.equal(
    resolveProtectedClinicRoute({ isAuthenticated: false, isRestoring: true }),
    'loading'
  );
  assert.equal(
    resolveProtectedClinicRoute({ isAuthenticated: false, isRestoring: false }),
    ROUTES.CLINIC_LOGIN
  );
  assert.equal(
    resolveProtectedClinicRoute({ isAuthenticated: true, isRestoring: false }),
    'allow'
  );
});

test('7 & 8. Homepage uses OpenClinicalWorkspaceButton, Dashboard links to /workspace, and /workspace route is preserved', () => {
  const publicLayout = fs.readFileSync(path.join(SRC_ROOT, 'components/public/PublicLayout.jsx'), 'utf8');
  const landingPage = fs.readFileSync(path.join(SRC_ROOT, 'pages/LandingPage.jsx'), 'utf8');
  const clinicDashboard = fs.readFileSync(path.join(SRC_ROOT, 'pages/clinic/ClinicDashboardPage.jsx'), 'utf8');
  const appJsx = fs.readFileSync(path.join(SRC_ROOT, 'App.jsx'), 'utf8');

  assert.match(publicLayout, /<OpenClinicalWorkspaceButton/);
  assert.match(landingPage, /<OpenClinicalWorkspaceButton/);
  assert.match(clinicDashboard, /to="\/workspace"/);
  assert.match(clinicDashboard, /clinicId:\s*activeClinicId/);
  assert.match(appJsx, /<Route path="\/workspace" element={<DashboardPage \/>} \/>/);
});

test('9. LandingPage hero CTA (Try Clinical Workspace) and desktop/mobile nav CTAs all use session-aware navigation and preserve post-login destination', () => {
  const publicLayout = fs.readFileSync(path.join(SRC_ROOT, 'components/public/PublicLayout.jsx'), 'utf8');
  const landingPage = fs.readFileSync(path.join(SRC_ROOT, 'pages/LandingPage.jsx'), 'utf8');
  const buttonSrc = fs.readFileSync(
    path.join(SRC_ROOT, 'components/public/OpenClinicalWorkspaceButton.jsx'),
    'utf8'
  );

  // Hero CTA must not bypass session-aware navigation via static <Link to="/workspace">
  assert.doesNotMatch(landingPage, /to="\/workspace"/);
  assert.match(
    landingPage,
    /<OpenClinicalWorkspaceButton[\s\S]*?>[\s\S]*?Try Clinical Workspace[\s\S]*?<\/OpenClinicalWorkspaceButton>/
  );
  // Both desktop and mobile nav CTAs in PublicLayout use OpenClinicalWorkspaceButton
  const layoutBtnMatches = publicLayout.match(/<OpenClinicalWorkspaceButton/g) || [];
  assert.ok(layoutBtnMatches.length >= 2, 'Expected both desktop and mobile OpenClinicalWorkspaceButton');
  // Unauthenticated redirect preserves intended post-login destination (/clinic/dashboard)
  assert.match(buttonSrc, /ROUTES\.CLINIC_LOGIN/);
  assert.match(buttonSrc, /from:\s*\{\s*pathname:\s*ROUTES\.CLINIC_DASHBOARD\s*\}/);
});
