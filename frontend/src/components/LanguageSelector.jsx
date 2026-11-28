import { Globe } from 'lucide-react';
import { CONSULTATION_LANGUAGES } from '../data/languages';

export function LanguageSelector({ selectedLanguage, onSelectLanguage }) {
  return (
    <div>
      <div className="mb-3 flex items-center gap-2 text-sm font-medium text-slate-700">
        <Globe className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
        <span>Consultation Language</span>
      </div>

      <div
        className="grid grid-cols-1 gap-3 sm:grid-cols-3"
        role="radiogroup"
        aria-label="Consultation Language"
      >
        {CONSULTATION_LANGUAGES.map((lang) => {
          const isSelected = selectedLanguage === lang.id;
          return (
            <button
              key={lang.id}
              type="button"
              role="radio"
              aria-checked={isSelected}
              onClick={() => onSelectLanguage(lang.id)}
              className={`flex cursor-pointer flex-col items-start rounded-xl border p-4 text-left transition ${
                isSelected
                  ? 'border-[#0F766E] bg-teal-50/60 ring-1 ring-[#0F766E]'
                  : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/70'
              }`}
            >
              <div className="flex w-full items-center justify-between">
                <span className="text-sm font-semibold text-slate-900">{lang.label}</span>
                <span
                  className={`text-xs font-medium ${
                    isSelected ? 'text-[#0F766E]' : 'text-slate-500'
                  }`}
                >
                  {lang.nativeLabel}
                </span>
              </div>
              <span className="mt-1 text-xs text-slate-500">{lang.description}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
