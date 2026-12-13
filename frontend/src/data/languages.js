export const CONSULTATION_LANGUAGES = [
  {
    id: 'auto',
    label: 'Auto',
    nativeLabel: 'Auto-Detect',
    description: 'Automatically detect spoken clinical language',
  },
  {
    id: 'en',
    label: 'English',
    nativeLabel: 'English',
    description: 'English consultation',
  },
  {
    id: 'kn',
    label: 'Kannada',
    nativeLabel: 'ಕನ್ನಡ',
    description: 'Kannada & English code-mixed consultation',
  },
  {
    id: 'hi',
    label: 'Hindi',
    nativeLabel: 'हिन्दी',
    description: 'Hindi & English code-mixed consultation',
  },
];

export function getLanguageLabel(langId) {
  const found = CONSULTATION_LANGUAGES.find((item) => item.id === langId);
  if (found) {
    // For English, don't duplicate the label (English (English) looks odd)
    return found.label === found.nativeLabel
      ? found.label
      : `${found.label} (${found.nativeLabel})`;
  }
  return 'Auto';
}
