import { Link } from 'react-router-dom';
import { ArrowRight, HeartHandshake, ShieldCheck, Users, Volume2 } from 'lucide-react';
import { PublicLayout } from '../components/public/PublicLayout';
import { OpenClinicalWorkspaceButton } from '../components/public/OpenClinicalWorkspaceButton';

export function AboutPage() {
  return (
    <PublicLayout>
      {/* Mission Hero */}
      <section className="border-b border-[#E4DDD0]">
        <div className="mx-auto max-w-4xl px-4 py-16 sm:px-6 lg:px-8">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
            About NidanFlow
          </p>
          <h1 className="font-editorial mt-4 text-4xl leading-tight text-[#0F1E2E] sm:text-5xl">
            Built for how outpatient care actually sounds—and what patients need afterward.
          </h1>
          <p className="mt-6 text-base leading-relaxed text-[#4A5A6A] sm:text-lg">
            Outpatient doctors spend too much of every visit typing into screens instead of focusing
            on the person across the desk. NidanFlow is a healthcare SaaS platform designed to turn
            natural multilingual consultations into clinician-reviewed records and understandable
            patient guidance.
          </p>
        </div>
      </section>

      {/* Core Pillars */}
      <section className="border-b border-[#E4DDD0] bg-white">
        <div className="mx-auto grid max-w-6xl grid-cols-1 gap-8 px-4 py-16 sm:px-6 md:grid-cols-3 lg:px-8">
          <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-6">
            <Users className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
            <h2 className="mt-4 text-lg font-semibold text-[#0F1E2E]">
              Clinician-Confirmed Roles
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-[#4A5A6A]">
              Speakers are never guessed silently from speaking order or pitch. Clinicians confirm
              who is Doctor, Patient, or Caregiver before clinical extraction runs.
            </p>
          </div>

          <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-6">
            <ShieldCheck className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
            <h2 className="mt-4 text-lg font-semibold text-[#0F1E2E]">
              Responsible AI &amp; Oversight
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-[#4A5A6A]">
              Incomplete dosages, ambiguous durations, and unattributed statements block approval
              until verified. Every approved summary is bound to a SHA-256 content hash.
            </p>
          </div>

          <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-6">
            <Volume2 className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
            <h2 className="mt-4 text-lg font-semibold text-[#0F1E2E]">
              Vernacular Patient Clarity
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-[#4A5A6A]">
              Approved instructions can be synthesized in Kannada or Hindi and paired with an
              English reference so patients leave knowing exactly what to do.
            </p>
          </div>
        </div>
      </section>

      {/* Connected-Care Direction */}
      <section className="mx-auto max-w-4xl px-4 py-14 sm:px-6 lg:px-8">
        <div className="border border-[#E4DDD0] bg-[#F2EDE3] p-8">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.16em] text-[#0F766E]">
            <HeartHandshake className="h-4 w-4" aria-hidden="true" />
            <span>Clinician Oversight &amp; Connected Care</span>
          </div>
          <h2 className="font-editorial mt-3 text-2xl text-[#0F1E2E]">
            Clinical decision support—with the doctor always in command.
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-[#4A5A6A]">
            NidanFlow supports outpatient documentation and patient communication; it does not
            replace clinical judgment, and clinician review and sign-off remain mandatory for every
            record. As we expand into connected patient care, upcoming medication reminder
            workflows across WhatsApp, SMS, and an offline-capable Patient PWA will only surface
            prescriptions explicitly approved by the treating doctor.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <OpenClinicalWorkspaceButton className="inline-flex items-center gap-2 bg-[#0F766E] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#0D5E58]">
              <span>Open Clinical Workspace</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </OpenClinicalWorkspaceButton>
            <Link
              to="/for-clinics"
              className="inline-flex items-center border border-[#E4DDD0] bg-white px-5 py-2.5 text-sm font-medium text-[#0F1E2E] hover:border-[#0F766E]"
            >
              For Clinics
            </Link>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
