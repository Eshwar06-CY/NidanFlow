import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, Info } from 'lucide-react';
import { ClinicPortalLayout } from '../../components/clinic/ClinicPortalLayout';

const STEPS = [
  'Clinic Info',
  'Address & Contact',
  'Configuration',
  'Initial Roster',
];

export function ClinicOnboardingPage() {
  const [step, setStep] = useState(0);
  const [data, setData] = useState({
    clinicName: '',
    clinicType: 'Outpatient General Practice',
    addressLine: '',
    city: '',
    state: 'Karnataka',
    phone: '',
    primaryLanguage: 'kn',
    requireConsentBeforeMic: true,
    leadDoctorName: '',
    leadDoctorEmail: '',
  });
  const [savedNotice, setSavedNotice] = useState('');

  const handleFinish = (e) => {
    e.preventDefault();
    setSavedNotice(
      'Onboarding draft validated in UI. Persistent clinic provisioning will activate once backend authentication (/api/v1/auth) is enabled.'
    );
  };

  return (
    <ClinicPortalLayout
      title="Clinic onboarding preview"
      subtitle="Configure clinic profile, default consultation language, and initial doctor/staff details before going live."
    >
      <div className="mb-6 flex flex-wrap gap-2 border-b border-[#E4DDD0] pb-4">
        {STEPS.map((label, idx) => (
          <button
            key={label}
            type="button"
            onClick={() => setStep(idx)}
            className={`cursor-pointer px-3 py-1.5 text-xs font-medium transition-colors ${
              step === idx
                ? 'bg-[#0F766E] text-white'
                : 'border border-[#E4DDD0] bg-[#FAF7F2] text-[#4A5A6A] hover:text-[#0F1E2E]'
            }`}
          >
            {idx + 1}. {label}
          </button>
        ))}
      </div>

      {savedNotice && (
        <div
          role="status"
          className="mb-5 flex items-start gap-2.5 border border-amber-300 bg-amber-50 p-3.5 text-xs text-amber-900"
        >
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
          <span>{savedNotice}</span>
        </div>
      )}

      <form onSubmit={handleFinish} className="space-y-4">
        {step === 0 && (
          <>
            <div>
              <label htmlFor="onb-name" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                Clinic Display Name
              </label>
              <input
                id="onb-name"
                type="text"
                value={data.clinicName}
                onChange={(e) => setData({ ...data, clinicName: e.target.value })}
                placeholder="e.g. Koramangala Family Clinic"
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label htmlFor="onb-type" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                Practice Type
              </label>
              <select
                id="onb-type"
                value={data.clinicType}
                onChange={(e) => setData({ ...data, clinicType: e.target.value })}
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              >
                <option>Outpatient General Practice</option>
                <option>Internal Medicine &amp; Diabetology</option>
                <option>Pediatrics</option>
                <option>Multi-Specialty Polyclinic</option>
              </select>
            </div>
          </>
        )}

        {step === 1 && (
          <>
            <div>
              <label htmlFor="onb-addr" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                Street Address
              </label>
              <input
                id="onb-addr"
                type="text"
                value={data.addressLine}
                onChange={(e) => setData({ ...data, addressLine: e.target.value })}
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="onb-city" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                  City
                </label>
                <input
                  id="onb-city"
                  type="text"
                  value={data.city}
                  onChange={(e) => setData({ ...data, city: e.target.value })}
                  className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
                />
              </div>
              <div>
                <label htmlFor="onb-phone" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                  Reception Phone
                </label>
                <input
                  id="onb-phone"
                  type="tel"
                  value={data.phone}
                  onChange={(e) => setData({ ...data, phone: e.target.value })}
                  className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
                />
              </div>
            </div>
          </>
        )}

        {step === 2 && (
          <>
            <div>
              <label htmlFor="onb-lang" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                Default Patient Summary Language
              </label>
              <select
                id="onb-lang"
                value={data.primaryLanguage}
                onChange={(e) => setData({ ...data, primaryLanguage: e.target.value })}
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              >
                <option value="kn">Kannada (ಕನ್ನಡ)</option>
                <option value="hi">Hindi (हिन्दी)</option>
                <option value="en">Indian English</option>
              </select>
            </div>
            <label className="flex items-center gap-2.5 text-sm text-[#0F1E2E]">
              <input
                type="checkbox"
                checked={data.requireConsentBeforeMic}
                onChange={(e) => setData({ ...data, requireConsentBeforeMic: e.target.checked })}
                className="h-4 w-4 text-[#0F766E]"
              />
              <span>Require explicit patient recording consent before microphone activation</span>
            </label>
          </>
        )}

        {step === 3 && (
          <>
            <div>
              <label htmlFor="onb-doc" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                Lead Clinician Name
              </label>
              <input
                id="onb-doc"
                type="text"
                value={data.leadDoctorName}
                onChange={(e) => setData({ ...data, leadDoctorName: e.target.value })}
                placeholder="Dr. Ananya Rao"
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label htmlFor="onb-doc-email" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                Lead Clinician Email
              </label>
              <input
                id="onb-doc-email"
                type="email"
                value={data.leadDoctorEmail}
                onChange={(e) => setData({ ...data, leadDoctorEmail: e.target.value })}
                placeholder="doctor@clinic.in"
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
            </div>
          </>
        )}

        <div className="flex items-center justify-between border-t border-[#E4DDD0] pt-4">
          <button
            type="button"
            disabled={step === 0}
            onClick={() => setStep((s) => Math.max(0, s - 1))}
            className="border border-[#E4DDD0] px-4 py-2 text-sm font-medium text-[#0F1E2E] disabled:opacity-40"
          >
            Previous
          </button>

          {step < STEPS.length - 1 ? (
            <button
              type="button"
              onClick={() => setStep((s) => Math.min(STEPS.length - 1, s + 1))}
              className="bg-[#0F766E] px-5 py-2 text-sm font-medium text-white hover:bg-[#0D5E58]"
            >
              Next Step
            </button>
          ) : (
            <button
              type="submit"
              className="inline-flex items-center gap-1.5 bg-[#0F766E] px-5 py-2 text-sm font-medium text-white hover:bg-[#0D5E58]"
            >
              <Check className="h-4 w-4" aria-hidden="true" />
              <span>Save Onboarding Draft</span>
            </button>
          )}
        </div>

        <p className="text-xs text-[#4A5A6A]">
          Looking for the consultation prototype?{' '}
          <Link to="/workspace" className="font-medium text-[#0F766E] hover:underline">
            Open Clinical Workspace
          </Link>
        </p>
      </form>
    </ClinicPortalLayout>
  );
}
