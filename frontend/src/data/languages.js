export const CONSULTATION_LANGUAGES = [
  {
    id: 'auto',
    label: 'Auto',
    nativeLabel: 'Auto-Detect',
    description: 'Automatically detect spoken clinical language',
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
  return found ? `${found.label} (${found.nativeLabel})` : 'Auto';
}
