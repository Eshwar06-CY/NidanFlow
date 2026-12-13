/**
 * Pure PWA installation-state helpers for NidanFlow Patient Care.
 * Supports Android/Desktop `beforeinstallprompt`, `appinstalled`, standalone detection,
 * and contextual iOS/iPadOS Safari Add-to-Home-Screen instructions.
 */

export function isStandaloneDisplay(win = typeof window !== 'undefined' ? window : undefined) {
  if (!win) return false;
  try {
    if (win.matchMedia && win.matchMedia('(display-mode: standalone)').matches) {
      return true;
    }
    if (win.navigator && win.navigator.standalone === true) {
      return true;
    }
  } catch {
    // ignore matchMedia errors
  }
  return false;
}

export function isIosDevice(nav = typeof navigator !== 'undefined' ? navigator : undefined) {
  if (!nav) return false;
  const ua = String(nav.userAgent || '');
  const platform = String(nav.platform || '');
  const maxTouchPoints = Number(nav.maxTouchPoints || 0);
  if (/iPhone|iPad|iPod/i.test(ua)) return true;
  // iPadOS 13+ reports MacIntel with touch points
  if (platform === 'MacIntel' && maxTouchPoints > 1) return true;
  return false;
}

export function getInstallMode({ isInstalled, hasInstallPrompt, isIos }) {
  if (isInstalled) return 'installed';
  if (hasInstallPrompt) return 'prompt';
  if (isIos) return 'ios';
  return 'manual';
}

export const IOS_INSTALL_STEPS = [
  'Open NidanFlow in Safari.',
  'Tap the Share button at the bottom of the screen.',
  'Select "Add to Home Screen".',
  'Tap "Add" to confirm installation.',
];
