import { Link } from 'react-router-dom';
import { ArrowRight, Building2, Check, ClipboardCheck, ShieldCheck } from 'lucide-react';
import { PublicLayout } from '../components/public/PublicLayout';
import { OpenClinicalWorkspaceButton } from '../components/public/OpenClinicalWorkspaceButton';

export function ForClinicsPage() {
  return (
    <PublicLayout>
      <section className="border-b border-[#E4DDD0]">
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-10 px-4 py-14 sm:px-6 lg:grid-cols-12 lg:px-8">
          <div className="lg:col-span-6">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
              For Outpatient Clinics
            </p>
            <h1 className="font-editorial mt-4 text-4xl leading-tight text-[#0F1E2E] sm:text-5xl">
              Consistent clinical records across every consultation room.
            </h1>
            <p className="mt-5 text-base leading-relaxed text-[#4A5A6A]">
              Designed for multi-doctor clinics and primary care practices that want cleaner OPD
              notes, verifiable approvals, and multilingual patient instructions without disrupting
              how doctors speak with patients.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link
                to="/clinic/register"
                className="inline-flex items-center gap-2 bg-[#0F766E] px-5 py-3 text-sm font-medium text-white hover:bg-[#0D5E58]"
              >
                <span>Register Your Clinic</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                to="/clinic/login"
                className="border border-[#E4DDD0] bg-white px-5 py-3 text-sm font-medium text-[#0F1E2E] hover:border-[#0F766E]"
              >
                Clinic Sign In
              </Link>
            </div>
          </div>

          <div className="lg:col-span-6">
            <div className="overflow-hidden border border-[#E4DDD0] bg-[#F2EDE3]">
              <img
                src="/images/clinic-editorial.jpg"
                alt="Calm modern outpatient clinic reception and sunlit corridor"
                className="h-auto w-full object-cover"
                loading="lazy"
              />
            </div>
          </div>
        </div>
      </section>

      <section className="border-b border-[#E4DDD0] bg-white">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:px-8">
          <h2 className="font-editorial text-3xl text-[#0F1E2E]">
            Built for multi-clinic teams and clinical governance
          </h2>
          <div className="mt-8 grid grid-cols-1 gap-8 md:grid-cols-3">
            <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-6">
              <Building2 className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
              <h3 className="mt-4 text-base font-semibold text-[#0F1E2E]">
                Clinic-Scoped Isolation
              </h3>
              <p className="mt-2 text-sm text-[#4A5A6A]">
                Authenticated clinic accounts with role-based permissions for clinic admins,
                doctors, clinical staff, receptionists, and auditors.
              </p>
            </div>

            <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-6">
              <ClipboardCheck className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
              <h3 className="mt-4 text-base font-semibold text-[#0F1E2E]">
                Verifiable Approvals
              </h3>
              <p className="mt-2 text-sm text-[#4A5A6A]">
                Only authorized doctors can approve clinical notes and prescriptions, bound to
                SHA-256 content-hash verification and automatic invalidation on edits.
              </p>
            </div>

            <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-6">
              <ShieldCheck className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
              <h3 className="mt-4 text-base font-semibold text-[#0F1E2E]">
                Patient-Care Continuity
              </h3>
              <p className="mt-2 text-sm text-[#4A5A6A]">
                Share approved Kannada, Hindi, or English summaries and audio in-clinic today, with
                a Patient Medication Reminder PWA planned on our connected-care roadmap.
              </p>
            </div>
          </div>

          <div className="mt-10 border border-[#E4DDD0] bg-[#E6EFEA]/60 p-6">
            <h3 className="text-sm font-semibold uppercase tracking-wider text-[#0F766E]">
              Clinic Onboarding Journey
            </h3>
            <ul className="mt-3 grid grid-cols-1 gap-2 text-sm text-[#0F1E2E] sm:grid-cols-2">
              <li className="flex items-center gap-2">
                <Check className="h-4 w-4 text-[#0F766E]" /> Create clinic tenant &amp; administrator login
              </li>
              <li className="flex items-center gap-2">
                <Check className="h-4 w-4 text-[#0F766E]" /> Select active clinic context in Clinic Dashboard
              </li>
              <li className="flex items-center gap-2">
                <Check className="h-4 w-4 text-[#0F766E]" /> Configure consent &amp; consultation language defaults
              </li>
              <li className="flex items-center gap-2">
                <Check className="h-4 w-4 text-[#0F766E]" /> Launch the Clinical Workspace for Demo or Live visits
              </li>
            </ul>
            <div className="mt-5 flex flex-wrap items-center gap-4">
              <OpenClinicalWorkspaceButton className="inline-flex items-center gap-1.5 bg-[#0F766E] px-4 py-2 text-sm font-medium text-white hover:bg-[#0D5E58]">
                <span>Open Clinical Workspace</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </OpenClinicalWorkspaceButton>
              <Link
                to="/clinic/onboarding"
                className="inline-flex items-center gap-1.5 text-sm font-medium text-[#0F766E] hover:underline"
              >
                <span>Preview Clinic Onboarding Checklist</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </div>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
