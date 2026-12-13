import { Link } from 'react-router-dom';
import { ArrowRight, Bell, BrainCircuit, ShieldCheck } from 'lucide-react';
import { PublicLayout } from '../components/public/PublicLayout';
import { OpenClinicalWorkspaceButton } from '../components/public/OpenClinicalWorkspaceButton';

const FEATURE_CATEGORIES = [
  {
    id: 'clinical-intelligence',
    eyebrow: 'Clinical Intelligence',
    title: 'Voice-first documentation built for Indian outpatient speech',
    icon: BrainCircuit,
    items: [
      {
        name: 'Voice-First Consultation Capture',
        status: 'Available',
        description:
          'Capture short or multi-minute consultations directly from the browser microphone without interrupting the patient conversation.',
      },
      {
        name: 'Multilingual Transcription',
        status: 'Available',
        description:
          'Supports Kannada, Hindi, and code-mixed Indian English consultations with timestamped transcript segments.',
      },
      {
        name: 'Speaker Attribution & Overrides',
        status: 'Available',
        description:
          'Clinicians map detected speakers to Doctor, Patient, or Caregiver and can override individual segments before extraction.',
      },
      {
        name: 'Structured Clinical Notes',
        status: 'Available',
        description:
          'Generates chief complaint, symptom duration, vitals, and clinical assessment drafts with source-segment provenance.',
      },
      {
        name: 'Prescription Extraction & Review',
        status: 'Available',
        description:
          'Structures medication name, dosage, frequency, and duration, and supports voice-assisted or manual clinician edits.',
      },
    ],
  },
  {
    id: 'clinical-safety',
    eyebrow: 'Clinical Safety',
    title: 'Deterministic guardrails before any record is approved',
    icon: ShieldCheck,
    items: [
      {
        name: 'Clinician Confirmation Gates',
        status: 'Available',
        description:
          'Speaker role mappings and final clinical records require explicit clinician confirmation; edits automatically invalidate prior approvals.',
      },
      {
        name: 'Deterministic Prescription Validation',
        status: 'Available',
        description:
          'Flags missing dosages, ambiguous frequencies, or uncertain durations and blocks approval until resolved by the doctor.',
      },
      {
        name: 'Source-Separated Vitals & History',
        status: 'Available',
        description:
          'Patient-reported vitals and home medications remain separate from doctor-measured vitals and active prescriptions.',
      },
      {
        name: 'Explicit Recording Consent',
        status: 'Available',
        description:
          'Recording and transcription require an active, time-bound consent grant bound to the consultation.',
      },
      {
        name: 'Approval-Controlled Communication',
        status: 'Available',
        description:
          'Patient audio synthesis and care summaries are gated behind SHA-256 content-hash clinical approval.',
      },
    ],
  },
  {
    id: 'connected-patient-care',
    eyebrow: 'Connected Patient Care',
    title: 'Clear guidance in the clinic and continuity at home',
    icon: Bell,
    items: [
      {
        name: 'Doctor-Approved Multilingual Summaries',
        status: 'Available',
        description:
          'Presents plain-language care instructions in Kannada, Hindi, or English alongside an English clinical reference.',
      },
      {
        name: 'Regional Patient Audio & WhatsApp Handoff',
        status: 'Available',
        description:
          'Synthesizes spoken patient instructions in Kannada or Hindi and formats a structured WhatsApp care package.',
      },
      {
        name: 'Patient Medication Reminder PWA',
        status: 'Planned',
        description:
          'Dedicated installable patient web app displaying only clinician-approved care summaries and medication timings.',
      },
      {
        name: 'WhatsApp, SMS & PWA Push Reminders',
        status: 'Planned',
        description:
          'Multi-channel scheduled reminders helping patients follow prescribed morning, afternoon, and night doses.',
      },
      {
        name: 'Offline Schedules & Conflict-Safe Sync',
        status: 'Planned',
        description:
          'Previously synchronized schedules and prescriptions remain accessible offline; recorded reminder responses queue and sync when reconnected.',
      },
    ],
  },
];

export function FeaturesPage() {
  return (
    <PublicLayout>
      <section className="border-b border-[#E4DDD0]">
        <div className="mx-auto max-w-5xl px-4 py-14 sm:px-6 lg:px-8 lg:py-18">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
            Feature Catalogue
          </p>
          <h1 className="font-editorial mt-4 text-4xl leading-tight text-[#0F1E2E] sm:text-5xl">
            Designed for clinical accuracy today, and connected patient adherence ahead.
          </h1>
          <p className="mt-5 max-w-3xl text-base leading-relaxed text-[#4A5A6A] sm:text-lg">
            Every capability below is labeled transparently as currently <strong>Available</strong>{' '}
            in the clinic platform or <strong>Planned</strong> on the connected-care roadmap.
          </p>
        </div>
      </section>

      <section className="border-b border-[#E4DDD0] bg-white">
        <div className="mx-auto max-w-6xl space-y-16 px-4 py-16 sm:px-6 lg:px-8">
          {FEATURE_CATEGORIES.map((category) => {
            const Icon = category.icon;
            return (
              <div key={category.id}>
                <div className="flex flex-wrap items-center gap-3 border-b border-[#E4DDD0] pb-4">
                  <span className="flex h-9 w-9 items-center justify-center border border-[#E4DDD0] bg-[#FAF7F2] text-[#0F766E]">
                    <Icon className="h-4.5 w-4.5" aria-hidden="true" />
                  </span>
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#0F766E]">
                      {category.eyebrow}
                    </p>
                    <h2 className="font-editorial text-2xl text-[#0F1E2E] sm:text-3xl">
                      {category.title}
                    </h2>
                  </div>
                </div>

                <div className="mt-6 grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
                  {category.items.map((item) => {
                    const isPlanned = item.status === 'Planned';
                    return (
                      <div
                        key={item.name}
                        className="flex flex-col justify-between border border-[#E4DDD0] bg-[#FAF7F2] p-6"
                      >
                        <div>
                          <div className="flex items-start justify-between gap-3">
                            <h3 className="text-base font-semibold text-[#0F1E2E]">{item.name}</h3>
                            <span
                              className={`shrink-0 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
                                isPlanned
                                  ? 'border border-amber-300 bg-amber-50 text-amber-900'
                                  : 'border border-[#0F766E]/30 bg-[#E6EFEA] text-[#0F766E]'
                              }`}
                            >
                              {item.status}
                            </span>
                          </div>
                          <p className="mt-2.5 text-sm leading-relaxed text-[#4A5A6A]">
                            {item.description}
                          </p>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      <section className="bg-[#0F1E2E] text-[#FAF7F2]">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-6 px-4 py-14 sm:px-6 md:flex-row md:items-center lg:px-8">
          <div>
            <h2 className="font-editorial text-3xl sm:text-4xl">
              Ready to evaluate NidanFlow in your clinic?
            </h2>
            <p className="mt-2 max-w-xl text-sm text-[#CBD5E1]">
              Sign in to the clinic portal or register your practice to test Demo and Live
              consultation workflows.
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <OpenClinicalWorkspaceButton className="inline-flex items-center gap-2 bg-[#0F766E] px-5 py-3 text-sm font-medium text-white hover:bg-[#0D5E58]">
              <span>Open Clinical Workspace</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </OpenClinicalWorkspaceButton>
            <Link
              to="/clinic/register"
              className="border border-[#FAF7F2]/30 px-5 py-3 text-sm font-medium text-[#FAF7F2] hover:bg-white/10"
            >
              Register a Clinic
            </Link>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
