import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC_ROOT = path.resolve(__dirname, '..');

const PUBLIC_FILES = [
  'components/public/PublicLayout.jsx',
  'pages/LandingPage.jsx',
  'pages/ProductPage.jsx',
  'pages/FeaturesPage.jsx',
  'pages/AboutPage.jsx',
  'pages/ForClinicsPage.jsx',
  'pages/ContactPage.jsx',
];

test('1. App.jsx registers all 6 public routes and preserves clinic and workspace routes', () => {
  const appSrc = fs.readFileSync(path.join(SRC_ROOT, 'App.jsx'), 'utf8');
  for (const routePath of [
    '/',
    '/product',
    '/features',
    '/about',
    '/for-clinics',
    '/contact',
    '/clinic/login',
    '/clinic/register',
    '/clinic/forgot-password',
    '/clinic/onboarding',
    '/clinic/dashboard',
    '/workspace',
  ]) {
    assert.ok(
      appSrc.includes(`path="${routePath}"`),
      `Expected route path="${routePath}" in App.jsx`
    );
  }
});

test('2. Public pages and PublicLayout contain zero direct /workspace bypasses', () => {
  for (const rel of PUBLIC_FILES) {
    const content = fs.readFileSync(path.join(SRC_ROOT, rel), 'utf8');
    assert.doesNotMatch(
      content,
      /to="\/workspace"|navigate\(['"]\/workspace['"]\)|window\.location[^;\n]*\/workspace/,
      `Direct /workspace bypass found in ${rel}`
    );
  }
});

test('3. Public pages and PublicLayout contain zero prototype, hackathon, or stale Phase 1 copy', () => {
  const forbidden = /\b(prototype|hackathon|milestone|phase\s*1|being\s*wired|engineering\s*experiment)\b/i;
  for (const rel of PUBLIC_FILES) {
    const content = fs.readFileSync(path.join(SRC_ROOT, rel), 'utf8');
    assert.doesNotMatch(content, forbidden, `Forbidden positioning copy found in ${rel}`);
  }
});

test('4. PublicLayout links to all public routes and uses OpenClinicalWorkspaceButton', () => {
  const layout = fs.readFileSync(path.join(SRC_ROOT, 'components/public/PublicLayout.jsx'), 'utf8');
  for (const routePath of ['/product', '/features', '/for-clinics', '/about', '/contact', '/clinic/login', '/clinic/register']) {
    assert.ok(layout.includes(routePath), `Expected ${routePath} link in PublicLayout.jsx`);
  }
  const btnMatches = layout.match(/<OpenClinicalWorkspaceButton/g) || [];
  assert.ok(btnMatches.length >= 3, 'Expected desktop, mobile, and footer OpenClinicalWorkspaceButton');
});

test('5. Patient PWA and medication reminders are explicitly marked Planned on Product, Features, and Home pages', () => {
  for (const rel of ['pages/LandingPage.jsx', 'pages/ProductPage.jsx', 'pages/FeaturesPage.jsx']) {
    const content = fs.readFileSync(path.join(SRC_ROOT, rel), 'utf8');
    assert.match(content, /Planned/i, `Expected Planned label in ${rel}`);
    assert.match(content, /WhatsApp/i, `Expected WhatsApp reminder mention in ${rel}`);
  }
});

test('6. ContactPage does not fabricate delivery success without a backend mail endpoint', () => {
  const contact = fs.readFileSync(path.join(SRC_ROOT, 'pages/ContactPage.jsx'), 'utf8');
  assert.match(contact, /Automated enquiry delivery is not configured/i);
  assert.match(contact, /no\s+message was transmitted or stored on the server/i);
});
