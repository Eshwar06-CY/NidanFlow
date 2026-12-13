import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const SRC = path.resolve(import.meta.dirname, '..');

test('1. DashboardPage initializes detectedPills and guards duplicate consent submission', () => {
  const src = fs.readFileSync(path.join(SRC, 'pages/DashboardPage.jsx'), 'utf8');
  const matches = src.match(/detectedPills:\s*\[\]/g) || [];
  assert.ok(matches.length >= 2, 'Expected detectedPills: [] in both draft creation and recovery');
  assert.match(src, /if \(!pendingConsentDraft \|\| isRecordingConsent\) return;/);
  assert.match(src, /Array\.isArray\(pendingConsentDraft\.detectedPills\)/);
  assert.match(src, /Array\.isArray\(pendingConsentDraft\.transcript\)/);
});

test('2. RecordingPanel safely guards detectedPills and transcript and provides Retry Microphone', () => {
  const src = fs.readFileSync(path.join(SRC, 'components/RecordingPanel.jsx'), 'utf8');
  assert.match(src, /\(consultation\?\.detectedPills \|\| \[\]\)\.map/);
  assert.match(src, /\(consultation\?\.transcript \|\| \[\]\)\.length/);
  assert.match(src, /Retry Microphone/);
  assert.match(src, /micRetryCount/);
});

test('3. ConsentModal resets optional caregiver checkbox to false and states accurate audio retention', () => {
  const src = fs.readFileSync(path.join(SRC, 'components/ConsentModal.jsx'), 'utf8');
  assert.match(src, /useState\(false\)/);
  assert.match(src, /useEffect\(\(\) => \{\s*setCaregiverConsent\(false\);\s*\}, \[isOpen\]\)/);
  assert.match(src, /Raw consultation\s+recordings are processed temporarily/i);
  assert.match(src, /clinician-approved patient-facing audio summaries may be retained/i);
});

test('4. App wraps routes in WorkflowErrorBoundary with safe recovery actions', () => {
  const appSrc = fs.readFileSync(path.join(SRC, 'App.jsx'), 'utf8');
  assert.match(appSrc, /<WorkflowErrorBoundary>/);
  assert.match(appSrc, /<\/WorkflowErrorBoundary>/);

  const ebSrc = fs.readFileSync(path.join(SRC, 'components/WorkflowErrorBoundary.jsx'), 'utf8');
  assert.match(ebSrc, /getDerivedStateFromError/);
  assert.match(ebSrc, /Try Again/);
  assert.match(ebSrc, /Clinic Dashboard/);
  assert.doesNotMatch(ebSrc, /error\.stack/);
});
