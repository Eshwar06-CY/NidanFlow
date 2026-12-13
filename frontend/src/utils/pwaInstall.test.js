import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

import {
  getInstallMode,
  IOS_INSTALL_STEPS,
  isIosDevice,
  isStandaloneDisplay,
} from './pwaInstall.js';

const FRONTEND_ROOT = path.resolve(import.meta.dirname, '../..');
const PUBLIC_ROOT = path.join(FRONTEND_ROOT, 'public');

test('1. getInstallMode resolves installed, prompt, ios, and manual states', () => {
  assert.equal(getInstallMode({ isInstalled: true, hasInstallPrompt: true, isIos: true }), 'installed');
  assert.equal(getInstallMode({ isInstalled: false, hasInstallPrompt: true, isIos: false }), 'prompt');
  assert.equal(getInstallMode({ isInstalled: false, hasInstallPrompt: false, isIos: true }), 'ios');
  assert.equal(getInstallMode({ isInstalled: false, hasInstallPrompt: false, isIos: false }), 'manual');
});

test('2. isStandaloneDisplay detects display-mode standalone and navigator.standalone', () => {
  assert.equal(
    isStandaloneDisplay({ matchMedia: () => ({ matches: true }), navigator: {} }),
    true
  );
  assert.equal(
    isStandaloneDisplay({ matchMedia: () => ({ matches: false }), navigator: { standalone: true } }),
    true
  );
  assert.equal(
    isStandaloneDisplay({ matchMedia: () => ({ matches: false }), navigator: { standalone: false } }),
    false
  );
});

test('3. isIosDevice identifies iPhone, iPad, and iPadOS while excluding Android/Desktop', () => {
  assert.equal(isIosDevice({ userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)' }), true);
  assert.equal(isIosDevice({ userAgent: 'Mozilla/5.0 (iPad; CPU OS 17_0)' }), true);
  assert.equal(isIosDevice({ userAgent: 'Mozilla/5.0 (Macintosh)', platform: 'MacIntel', maxTouchPoints: 5 }), true);
  assert.equal(isIosDevice({ userAgent: 'Mozilla/5.0 (Linux; Android 14)', platform: 'Linux', maxTouchPoints: 5 }), false);
  assert.equal(isIosDevice({ userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)', platform: 'Win32', maxTouchPoints: 0 }), false);
});

test('4. manifest.webmanifest is valid with real 192x192, 512x512, and maskable PNG icons', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(PUBLIC_ROOT, 'manifest.webmanifest'), 'utf8'));
  assert.equal(manifest.start_url, '/patient');
  assert.equal(manifest.display, 'standalone');
  assert.ok(manifest.name && manifest.short_name);
  assert.equal(manifest.theme_color, '#0F766E');
  assert.equal(manifest.background_color, '#FAF7F2');

  const has192 = manifest.icons.some((i) => i.sizes === '192x192' && i.type === 'image/png');
  const has512 = manifest.icons.some((i) => i.sizes === '512x512' && i.type === 'image/png' && i.purpose === 'any');
  const hasMaskable = manifest.icons.some((i) => i.sizes === '512x512' && i.purpose === 'maskable');
  assert.equal(has192, true);
  assert.equal(has512, true);
  assert.equal(hasMaskable, true);

  for (const icon of manifest.icons) {
    const iconPath = path.join(PUBLIC_ROOT, icon.src.replace(/^\//, ''));
    const bytes = fs.readFileSync(iconPath);
    // PNG magic signature: 89 50 4E 47 0D 0A 1A 0A
    assert.deepEqual([...bytes.subarray(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  }
});

test('5. sw.js skips /api/* and PatientPortalPage handles install lifecycle & iOS guide', () => {
  const sw = fs.readFileSync(path.join(PUBLIC_ROOT, 'sw.js'), 'utf8');
  assert.match(sw, /\/api\//);
  assert.match(sw, /icon-192\.png/);
  assert.match(sw, /icon-512\.png/);

  const page = fs.readFileSync(path.join(FRONTEND_ROOT, 'src/pages/patient/PatientPortalPage.jsx'), 'utf8');
  assert.match(page, /beforeinstallprompt/);
  assert.match(page, /appinstalled/);
  assert.match(page, /Install NidanFlow App/);
  assert.equal(IOS_INSTALL_STEPS.length, 4);
});
