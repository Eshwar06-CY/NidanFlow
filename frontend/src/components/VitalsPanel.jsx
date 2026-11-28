import { HeartPulse } from 'lucide-react';

export function VitalsPanel({ vitals, onChange }) {
  const handleFieldChange = (field, value) => {
    onChange({
      ...vitals,
      [field]: value,
    });
  };

  return (
    <div>
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
          <HeartPulse className="h-3.5 w-3.5 text-[#0F766E]" aria-hidden="true" />
          <span>Vitals (Doctor-Measured / Primary)</span>
        </div>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div>
          <label htmlFor="vital-bp" className="block text-xs font-medium text-slate-600">
            Blood Pressure
          </label>
          <input
            id="vital-bp"
            type="text"
            value={vitals.bp}
            onChange={(e) => handleFieldChange('bp', e.target.value)}
            placeholder="e.g. 120/80 mmHg"
            className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
          />
        </div>
        <div>
          <label htmlFor="vital-pulse" className="block text-xs font-medium text-slate-600">
            Pulse
          </label>
          <input
            id="vital-pulse"
            type="text"
            value={vitals.pulse}
            onChange={(e) => handleFieldChange('pulse', e.target.value)}
            placeholder="e.g. 80 bpm"
            className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
          />
        </div>
        <div>
          <label htmlFor="vital-temp" className="block text-xs font-medium text-slate-600">
            Temperature
          </label>
          <input
            id="vital-temp"
            type="text"
            value={vitals.temperature}
            onChange={(e) => handleFieldChange('temperature', e.target.value)}
            placeholder="e.g. 98.6°F"
            className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
          />
        </div>
      </div>

      {(vitals.patientReported?.length > 0 ||
        vitals.caregiverReported?.length > 0 ||
        vitals.unknownSource?.length > 0) && (
        <div className="mt-3 space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs">
          <span className="block font-semibold uppercase tracking-wider text-slate-500">
            Separate Source-Attributed Vitals
          </span>
          {vitals.patientReported?.map((v, i) => (
            <div key={`pv-${i}`} className="flex flex-wrap items-center gap-2 text-sky-900">
              <span className="rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-sky-800">
                Patient-Reported
              </span>
              <span>
                {[v.bp && `BP: ${v.bp}`, v.pulse && `Pulse: ${v.pulse}`, v.temperature && `Temp: ${v.temperature}`]
                  .filter(Boolean)
                  .join(' | ')}
              </span>
              {v.excerpt && <span className="text-slate-500">“{v.excerpt}”</span>}
            </div>
          ))}
          {vitals.caregiverReported?.map((v, i) => (
            <div key={`cv-${i}`} className="flex flex-wrap items-center gap-2 text-violet-900">
              <span className="rounded-full border border-violet-200 bg-violet-50 px-2 py-0.5 text-[11px] font-semibold text-violet-800">
                Caregiver-Reported
              </span>
              <span>
                {[v.bp && `BP: ${v.bp}`, v.pulse && `Pulse: ${v.pulse}`, v.temperature && `Temp: ${v.temperature}`]
                  .filter(Boolean)
                  .join(' | ')}
              </span>
            </div>
          ))}
          {vitals.unknownSource?.map((v, i) => (
            <div key={`uv-${i}`} className="flex flex-wrap items-center gap-2 text-[#D97706]">
              <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-[#D97706]">
                UNKNOWN Source — Verify
              </span>
              <span>
                {[v.bp && `BP: ${v.bp}`, v.pulse && `Pulse: ${v.pulse}`, v.temperature && `Temp: ${v.temperature}`]
                  .filter(Boolean)
                  .join(' | ')}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
