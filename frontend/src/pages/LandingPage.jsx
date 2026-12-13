import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Bell,
  Check,
  ChevronDown,
  FileCheck2,
  Languages,
  Mic,
  ShieldCheck,
  Smartphone,
  Volume2,
} from 'lucide-react';
import { PublicLayout } from '../components/public/PublicLayout';
import { OpenClinicalWorkspaceButton } from '../components/public/OpenClinicalWorkspaceButton';

const WORKFLOW_STEPS = [
  {
    step: '01',
    title: 'Capture a natural consultation',
    body: 'Record directly from the clinic browser after explicit patient consent. Doctors and patients speak naturally in Kannada, Hindi, or code-mixed Indian English without pausing to type.',
    detail: 'Consent-bound capture · Short & multi-minute visits · Demo & Live workflows',
    icon: Mic,
  },
  {
    step: '02',
    title: 'Attribute speakers with clinician control',
    body: 'Spoken turns are organized into timestamped segments. The clinician confirms who is Doctor, Patient, or Caregiver—with segment-level overrides—before clinical structuring.',
    detail: 'Clinician-confirmed roles · Source-separated vitals · Segment provenance',
    icon: Languages,
  },
  {
    step: '03',
    title: 'Review structured notes and prescriptions',
    body: 'Inspect SOAP fields and extracted medications, apply voice or manual corrections with preview, and sign off only after deterministic safety checks pass.',
    detail: 'Prescription validation · Voice edit preview · SHA-256 approval gate',
    icon: FileCheck2,
  },
  {
    step: '04',
    title: 'Share clear multilingual patient care',
    body: 'Generate spoken patient instructions in Kannada or Hindi paired with a clear written summary and English reference, ready for in-clinic playback or WhatsApp handoff.',
    detail: 'Kannada & Hindi patient audio · English reference · WhatsApp summary',
    icon: Volume2,
  },
];

const FAQS = [
  {
    q: 'Does NidanFlow invent prescriptions or guess missing dosages?',
    a: 'No. Every extracted medication requires explicit doctor-attributed speech and passes deterministic validation. Missing dosages, frequencies, or durations are flagged for clinician review and block approval until resolved.',
  },
  {
    q: 'What happens if a patient mentions a medicine they took at home?',
    a: 'Patient-reported and caregiver-reported medications are separated into historical context and cannot populate the active prescription.',
  },
  {
    q: 'Can clinics evaluate the consultation workflow before configuring live speech?',
    a: 'Yes. The clinical workspace includes built-in Demo scenarios (Kannada Gastric, Hindi Fever, and Noisy OPD) alongside Live consultation capture.',
  },
  {
    q: 'How are clinic accounts and patient medication reminders handled?',
    a: 'Clinics can register, sign in, and manage multi-clinic memberships through the authenticated Clinic Portal. The Patient Medication Reminder PWA—with WhatsApp, SMS, push notifications, and offline schedule access—is currently planned on our connected-care roadmap.',
  },
];

export function LandingPage() {
  const [openFaq, setOpenFaq] = useState(0);

  return (
    <PublicLayout>
      {/* 1. Editorial Hero */}
      <section className="border-b border-[#E4DDD0]">
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-10 px-4 py-14 sm:px-6 lg:grid-cols-12 lg:px-8 lg:py-20">
          <div className="lg:col-span-6">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
              AI-Assisted Clinical Documentation &amp; Patient Care
            </p>
            <h1 className="font-editorial mt-4 text-4xl leading-[1.08] tracking-tight text-[#0F1E2E] sm:text-5xl lg:text-[3.5rem]">
              More time for the patient. Less time behind the screen.
            </h1>
            <p className="mt-6 max-w-xl text-base leading-relaxed text-[#4A5A6A] sm:text-lg">
              Good consultations deserve better documentation. NidanFlow helps clinics turn natural
              Kannada, Hindi, and Indian English conversations into doctor-reviewed clinical records
              and clear, multilingual patient instructions.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3.5">
              <OpenClinicalWorkspaceButton className="inline-flex items-center gap-2 bg-[#0F766E] px-6 py-3.5 text-sm font-medium text-white transition-colors hover:bg-[#0D5E58]">
                <span>Try Clinical Workspace</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </OpenClinicalWorkspaceButton>
              <Link
                to="/product"
                className="inline-flex items-center gap-2 border border-[#E4DDD0] bg-white px-6 py-3.5 text-sm font-medium text-[#0F1E2E] transition-colors hover:border-[#0F766E]"
              >
                <span>Explore Product</span>
              </Link>
            </div>

            <div className="mt-8 flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-[#E4DDD0] pt-5 text-xs text-[#4A5A6A]">
              <span>Kannada · Hindi · Indian English</span>
              <span>Clinician-confirmed approval</span>
              <span>Connected Clinic Portal</span>
            </div>
          </div>

          <div className="lg:col-span-6">
            <div className="overflow-hidden border border-[#E4DDD0] bg-[#F2EDE3]">
              <img
                src="/images/hero-consultation.jpg"
                alt="An Indian clinician conversing face-to-face with a patient in a sunlit outpatient clinic"
                className="h-auto w-full object-cover"
                loading="eager"
              />
            </div>
          </div>
        </div>
      </section>

      {/* 2. Product Introduction */}
      <section className="border-b border-[#E4DDD0] bg-[#F2EDE3]/60">
        <div className="mx-auto grid max-w-6xl grid-cols-1 gap-10 px-4 py-16 sm:px-6 lg:grid-cols-12 lg:px-8">
          <div className="lg:col-span-5">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#5F7A6E]">
              The Outpatient Reality
            </p>
            <h2 className="font-editorial mt-3 text-3xl leading-tight text-[#0F1E2E] sm:text-4xl">
              An eight-minute OPD visit shouldn’t end with four minutes of typing.
            </h2>
          </div>
          <div className="space-y-4 text-base leading-relaxed text-[#4A5A6A] lg:col-span-7">
            <p>
              Real consultations in India switch mid-sentence between Kannada, Hindi, and English.
              Patients describe symptoms in everyday phrases, mention old tablets from home, and
              leave needing instructions they can actually remember and follow.
            </p>
            <p>
              NidanFlow listens only after explicit consent, keeps every speaker’s role clear, and
              prepares a structured draft for the doctor to verify—supporting clinical judgment
              while removing clerical drag.
            </p>
          </div>
        </div>
      </section>

      {/* 3. Voice-First Clinical Documentation Workflow */}
      <section id="workflow" className="border-b border-[#E4DDD0]">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:px-8">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="max-w-2xl">
              <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
                How NidanFlow Works
              </p>
              <h2 className="font-editorial mt-3 text-3xl text-[#0F1E2E] sm:text-4xl">
                Four deliberate steps from spoken visit to approved care summary.
              </h2>
            </div>
            <Link
              to="/features"
              className="inline-flex items-center gap-1.5 text-sm font-medium text-[#0F766E] hover:underline"
            >
              <span>View all features</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>

          <div className="mt-10 divide-y divide-[#E4DDD0] border-y border-[#E4DDD0]">
            {WORKFLOW_STEPS.map((item) => {
              const Icon = item.icon;
              return (
                <div
                  key={item.step}
                  className="grid grid-cols-1 gap-6 py-8 md:grid-cols-12 md:items-start"
                >
                  <div className="flex items-center gap-3 md:col-span-4">
                    <span className="font-editorial text-2xl text-[#0F766E]">{item.step}</span>
                    <span className="flex h-9 w-9 items-center justify-center border border-[#E4DDD0] bg-white text-[#0F766E]">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </span>
                    <h3 className="text-lg font-semibold text-[#0F1E2E]">{item.title}</h3>
                  </div>
                  <div className="md:col-span-5">
                    <p className="text-sm leading-relaxed text-[#4A5A6A]">{item.body}</p>
                  </div>
                  <div className="md:col-span-3">
                    <p className="border-l-2 border-[#0F766E]/40 pl-3 text-xs font-medium text-[#5F7A6E]">
                      {item.detail}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* 4. Doctor & Clinic Benefits */}
      <section className="border-b border-[#E4DDD0] bg-white">
        <div className="mx-auto grid max-w-6xl grid-cols-1 gap-10 px-4 py-16 sm:px-6 lg:grid-cols-2 lg:px-8">
          <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-8">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#0F766E]">
              For Doctors
            </p>
            <h3 className="font-editorial mt-2 text-2xl text-[#0F1E2E]">
              Stay eye-to-eye during the visit.
            </h3>
            <ul className="mt-5 space-y-3 text-sm text-[#4A5A6A]">
              <li className="flex items-start gap-2.5">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]" aria-hidden="true" />
                <span>Review structured SOAP notes instead of typing from scratch.</span>
              </li>
              <li className="flex items-start gap-2.5">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]" aria-hidden="true" />
                <span>Apply quick voice or manual edits with diff preview before approval.</span>
              </li>
              <li className="flex items-start gap-2.5">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]" aria-hidden="true" />
                <span>Keep patient-reported vitals separate from clinic measurements.</span>
              </li>
            </ul>
          </div>

          <div className="border border-[#E4DDD0] bg-[#FAF7F2] p-8">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#5F7A6E]">
              For Clinics &amp; Patients
            </p>
            <h3 className="font-editorial mt-2 text-2xl text-[#0F1E2E]">
              Consistent records and clearer follow-through.
            </h3>
            <ul className="mt-5 space-y-3 text-sm text-[#4A5A6A]">
              <li className="flex items-start gap-2.5">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]" aria-hidden="true" />
                <span>Multi-clinic workspace access with role-based permissions for doctors and staff.</span>
              </li>
              <li className="flex items-start gap-2.5">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]" aria-hidden="true" />
                <span>Approved regional voice summaries and WhatsApp care-summary handoff.</span>
              </li>
              <li className="flex items-start gap-2.5">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]" aria-hidden="true" />
                <span>Every approved summary is cryptographically bound to the reviewed note.</span>
              </li>
            </ul>
          </div>
        </div>
      </section>

      {/* 5. Clinical Safety Boundaries */}
      <section className="border-b border-[#E4DDD0]">
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-10 px-4 py-16 sm:px-6 lg:grid-cols-12 lg:px-8">
          <div className="lg:col-span-7">
            <div className="inline-flex items-center gap-2 border border-[#0F766E]/25 bg-[#E6EFEA] px-3 py-1 text-xs font-medium text-[#0F766E]">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Safety-First Architecture</span>
            </div>
            <h2 className="font-editorial mt-4 text-3xl text-[#0F1E2E] sm:text-4xl">
              Nothing reaches the patient without explicit doctor approval.
            </h2>
            <p className="mt-4 text-sm leading-relaxed text-[#4A5A6A] sm:text-base">
              Ambiguous durations, missing dosages, or unverified speaker turns automatically hold
              the consultation in review. Any edit after approval invalidates the previous sign-off
              and requires fresh clinician confirmation before audio or summaries can be shared.
            </p>
          </div>
          <div className="border border-[#E4DDD0] bg-white p-6 lg:col-span-5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
              Verified Safety Controls
            </h3>
            <dl className="mt-4 space-y-3 text-sm">
              <div className="flex justify-between border-b border-[#E4DDD0] pb-2">
                <dt className="text-[#4A5A6A]">Speaker Attribution</dt>
                <dd className="font-medium text-[#0F1E2E]">Clinician-Confirmed</dd>
              </div>
              <div className="flex justify-between border-b border-[#E4DDD0] pb-2">
                <dt className="text-[#4A5A6A]">Audio Synthesis</dt>
                <dd className="font-medium text-[#0F1E2E]">SHA-256 Approval Gated</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[#4A5A6A]">Recording Consent</dt>
                <dd className="font-medium text-[#0F1E2E]">Time-Bound &amp; Revocable</dd>
              </div>
            </dl>
          </div>
        </div>
      </section>

      {/* 6. Patient Experience & Medication Reminders (Planned) */}
      <section className="border-b border-[#E4DDD0] bg-[#F2EDE3]/70">
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-10 px-4 py-16 sm:px-6 lg:grid-cols-12 lg:px-8">
          <div className="lg:col-span-6">
            <div className="inline-flex items-center gap-2 border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-amber-900">
              <Bell className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Planned Connected-Care Roadmap</span>
            </div>
            <h2 className="font-editorial mt-4 text-3xl text-[#0F1E2E] sm:text-4xl">
              Patient medication reminders across WhatsApp, SMS, and an offline-capable PWA.
            </h2>
            <p className="mt-4 text-sm leading-relaxed text-[#4A5A6A] sm:text-base">
              We are expanding NidanFlow beyond the consultation room with a dedicated Patient PWA
              and multi-channel reminder engine—built to keep doctor-approved medication schedules
              accessible even when mobile connectivity drops.
            </p>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:col-span-6">
            <div className="border border-[#E4DDD0] bg-white p-5">
              <Smartphone className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
              <h3 className="mt-3 text-sm font-semibold text-[#0F1E2E]">
                WhatsApp, SMS &amp; Push (Planned)
              </h3>
              <p className="mt-1.5 text-xs leading-relaxed text-[#4A5A6A]">
                Timely dose reminders in the patient’s preferred language, triggered strictly from
                clinician-approved prescriptions.
              </p>
            </div>
            <div className="border border-[#E4DDD0] bg-white p-5">
              <ShieldCheck className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
              <h3 className="mt-3 text-sm font-semibold text-[#0F1E2E]">
                Offline Access &amp; Safe Sync (Planned)
              </h3>
              <p className="mt-1.5 text-xs leading-relaxed text-[#4A5A6A]">
                Previously synced schedules remain viewable offline; patient reminder responses queue
                locally and synchronize without duplicates once online.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* 7. FAQ */}
      <section className="border-b border-[#E4DDD0] bg-white">
        <div className="mx-auto max-w-4xl px-4 py-16 sm:px-6 lg:px-8">
          <h2 className="font-editorial text-3xl text-[#0F1E2E]">Common Questions</h2>
          <div className="mt-6 divide-y divide-[#E4DDD0] border-y border-[#E4DDD0]">
            {FAQS.map((item, idx) => {
              const isOpen = openFaq === idx;
              return (
                <div key={item.q} className="py-4">
                  <button
                    type="button"
                    aria-expanded={isOpen}
                    onClick={() => setOpenFaq(isOpen ? -1 : idx)}
                    className="flex w-full cursor-pointer items-center justify-between gap-4 text-left text-base font-medium text-[#0F1E2E]"
                  >
                    <span>{item.q}</span>
                    <ChevronDown
                      className={`h-4 w-4 shrink-0 text-[#4A5A6A] transition-transform ${
                        isOpen ? 'rotate-180' : ''
                      }`}
                    />
                  </button>
                  {isOpen && (
                    <p className="mt-2.5 text-sm leading-relaxed text-[#4A5A6A]">{item.a}</p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* 8. Final Clinic CTA */}
      <section className="bg-[#0F1E2E] text-[#FAF7F2]">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-6 px-4 py-14 sm:px-6 md:flex-row md:items-center lg:px-8">
          <div>
            <h2 className="font-editorial text-3xl sm:text-4xl">
              Bring calmer, safer documentation to your clinic.
            </h2>
            <p className="mt-2 max-w-xl text-sm text-[#CBD5E1]">
              Sign in to your Clinic Dashboard to launch the consultation workspace, or register a
              new clinic account.
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <OpenClinicalWorkspaceButton className="bg-[#0F766E] px-5 py-3 text-sm font-medium text-white hover:bg-[#0D5E58]">
              Open Clinical Workspace
            </OpenClinicalWorkspaceButton>
            <Link
              to="/contact"
              className="border border-[#FAF7F2]/30 px-5 py-3 text-sm font-medium text-[#FAF7F2] hover:bg-white/10"
            >
              Contact Us
            </Link>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
