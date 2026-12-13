import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Bell,
  Check,
  FileCheck2,
  Languages,
  Mic,
  ShieldCheck,
  Smartphone,
  Users,
  Volume2,
} from 'lucide-react';
import { PublicLayout } from '../components/public/PublicLayout';
import { OpenClinicalWorkspaceButton } from '../components/public/OpenClinicalWorkspaceButton';

const JOURNEY_STAGES = [
  {
    step: '01',
    title: 'Explicit Consent & Voice Capture',
    status: 'Available',
    icon: Mic,
    summary:
      'Every consultation begins with documented patient recording consent. Clinicians capture natural speech in Kannada, Hindi, or code-mixed Indian English without breaking eye contact.',
    points: [
      'Consent-gated microphone capture for short and multi-minute visits',
      'Supports Kannada, Hindi, and code-mixed Indian English',
      'Demo scenarios available for immediate workflow evaluation',
    ],
  },
  {
    step: '02',
    title: 'Transcript & Speaker Attribution',
    status: 'Available',
    icon: Users,
    summary:
      'Spoken turns are organized into timestamped segments. Clinicians confirm who is Doctor, Patient, or Caregiver—with segment-level overrides—before clinical structuring begins.',
    points: [
      'Neutral speaker labels confirmed explicitly by the clinician',
      'Segment-level role correction when multiple speakers share a turn',
      'Speaker changes automatically invalidate prior approvals',
    ],
  },
  {
    step: '03',
    title: 'Structured Clinical Note & Prescription Review',
    status: 'Available',
    icon: FileCheck2,
    summary:
      'NidanFlow prepares a structured SOAP draft and extracts candidate medications with deterministic safety validation—separating doctor orders from patient-reported history.',
    points: [
      'Doctor-measured vitals separated from patient-reported readings',
      'Missing dosage, frequency, or duration flagged for clinician review',
      'Voice-assisted or manual corrections with diff preview before applying',
    ],
  },
  {
    step: '04',
    title: 'Doctor Sign-Off & Multilingual Patient Care',
    status: 'Available',
    icon: Volume2,
    summary:
      'Once the clinician reviews and approves the record, NidanFlow binds the approved summary to a content hash and generates clear patient instructions in Kannada, Hindi, or English.',
    points: [
      'Approval-gated patient audio synthesis in Kannada and Hindi',
      'Clear patient explanation paired with an English reference',
      'Formatted WhatsApp care-summary handoff from the clinic workspace',
    ],
  },
  {
    step: '05',
    title: 'Connected Patient Care & Medication Reminders',
    status: 'Planned',
    icon: Bell,
    summary:
      'Approved prescriptions will connect directly to a dedicated Patient PWA and automated reminder channels so patients stay on schedule after leaving the clinic.',
    points: [
      'Planned: Medication reminders via WhatsApp, SMS, and PWA push notifications',
      'Planned: Offline-accessible synchronized medication schedules and care summaries',
      'Planned: Offline reminder-response recording with conflict-safe sync on reconnect',
    ],
  },
];

export function ProductPage() {
  return (
    <PublicLayout>
      {/* Product Hero */}
      <section className="border-b border-[#E4DDD0]">
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-10 px-4 py-14 sm:px-6 lg:grid-cols-12 lg:px-8 lg:py-20">
          <div className="lg:col-span-7">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
              NidanFlow Platform
            </p>
            <h1 className="font-editorial mt-4 text-4xl leading-[1.08] tracking-tight text-[#0F1E2E] sm:text-5xl">
              From spoken consultation to approved patient care—without losing clinical control.
            </h1>
            <p className="mt-5 max-w-2xl text-base leading-relaxed text-[#4A5A6A] sm:text-lg">
              NidanFlow connects outpatient consultation capture, clinician-reviewed SOAP notes and
              prescriptions, and multilingual patient communication in a single, safety-gated
              workflow.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3.5">
              <OpenClinicalWorkspaceButton className="inline-flex items-center gap-2 bg-[#0F766E] px-6 py-3.5 text-sm font-medium text-white transition-colors hover:bg-[#0D5E58]">
                <span>Open Clinical Workspace</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </OpenClinicalWorkspaceButton>
              <Link
                to="/features"
                className="inline-flex items-center gap-2 border border-[#E4DDD0] bg-white px-6 py-3.5 text-sm font-medium text-[#0F1E2E] transition-colors hover:border-[#0F766E]"
              >
                <span>Explore Feature Catalogue</span>
              </Link>
            </div>
          </div>

          <div className="lg:col-span-5">
            <div className="border border-[#E4DDD0] bg-white p-6">
              <p className="text-xs font-semibold uppercase tracking-wider text-[#0F766E]">
                Clinic-to-Patient Architecture
              </p>
              <dl className="mt-4 space-y-3 text-sm">
                <div className="flex items-start justify-between gap-4 border-b border-[#E4DDD0] pb-2.5">
                  <dt className="text-[#4A5A6A]">Consultation Languages</dt>
                  <dd className="text-right font-medium text-[#0F1E2E]">
                    Kannada · Hindi · Indian English
                  </dd>
                </div>
                <div className="flex items-start justify-between gap-4 border-b border-[#E4DDD0] pb-2.5">
                  <dt className="text-[#4A5A6A]">Speaker Attribution</dt>
                  <dd className="text-right font-medium text-[#0F1E2E]">
                    Clinician-Confirmed Roles
                  </dd>
                </div>
                <div className="flex items-start justify-between gap-4 border-b border-[#E4DDD0] pb-2.5">
                  <dt className="text-[#4A5A6A]">Clinical Sign-Off</dt>
                  <dd className="text-right font-medium text-[#0F1E2E]">
                    Deterministic Safety + Hash Gate
                  </dd>
                </div>
                <div className="flex items-start justify-between gap-4">
                  <dt className="text-[#4A5A6A]">Patient Reminders (PWA)</dt>
                  <dd className="text-right font-medium text-[#5F7A6E]">
                    Planned (WhatsApp · SMS · Push)
                  </dd>
                </div>
              </dl>
            </div>
          </div>
        </div>
      </section>

      {/* End-to-End Product Journey */}
      <section className="border-b border-[#E4DDD0] bg-white">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:px-8">
          <div className="max-w-2xl">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
              End-to-End Journey
            </p>
            <h2 className="font-editorial mt-3 text-3xl text-[#0F1E2E] sm:text-4xl">
              Five stages connecting the consultation room to home care.
            </h2>
          </div>

          <div className="mt-10 space-y-6">
            {JOURNEY_STAGES.map((stage) => {
              const Icon = stage.icon;
              const isPlanned = stage.status === 'Planned';
              return (
                <article
                  key={stage.step}
                  className="grid grid-cols-1 gap-6 border border-[#E4DDD0] bg-[#FAF7F2] p-6 md:grid-cols-12 md:p-8"
                >
                  <div className="md:col-span-5">
                    <div className="flex items-center gap-3">
                      <span className="font-editorial text-2xl text-[#0F766E]">{stage.step}</span>
                      <span className="flex h-9 w-9 items-center justify-center border border-[#E4DDD0] bg-white text-[#0F766E]">
                        <Icon className="h-4 w-4" aria-hidden="true" />
                      </span>
                      <span
                        className={`px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider ${
                          isPlanned
                            ? 'border border-amber-300 bg-amber-50 text-amber-900'
                            : 'border border-[#0F766E]/30 bg-[#E6EFEA] text-[#0F766E]'
                        }`}
                      >
                        {stage.status}
                      </span>
                    </div>
                    <h3 className="mt-4 text-xl font-semibold text-[#0F1E2E]">{stage.title}</h3>
                    <p className="mt-2 text-sm leading-relaxed text-[#4A5A6A]">{stage.summary}</p>
                  </div>

                  <div className="border-t border-[#E4DDD0] pt-4 md:col-span-7 md:border-l md:border-t-0 md:pl-8 md:pt-0">
                    <ul className="space-y-2.5 text-sm text-[#0F1E2E]">
                      {stage.points.map((pt) => (
                        <li key={pt} className="flex items-start gap-2.5">
                          <Check
                            className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E]"
                            aria-hidden="true"
                          />
                          <span>{pt}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      </section>

      {/* Connected Patient Experience Preview */}
      <section className="border-b border-[#E4DDD0] bg-[#F2EDE3]/60">
        <div className="mx-auto grid max-w-6xl grid-cols-1 gap-10 px-4 py-16 sm:px-6 lg:grid-cols-12 lg:px-8">
          <div className="lg:col-span-6">
            <div className="inline-flex items-center gap-2 border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-amber-900">
              <Smartphone className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Planned Product Experience</span>
            </div>
            <h2 className="font-editorial mt-4 text-3xl text-[#0F1E2E] sm:text-4xl">
              Patient care continues after the clinic visit.
            </h2>
            <p className="mt-4 text-sm leading-relaxed text-[#4A5A6A]">
              Many outpatient prescriptions fail at home because patients forget timings or lose
              paper slips. NidanFlow’s upcoming Patient PWA and reminder engine are designed to
              deliver doctor-approved schedules reliably, even on low-connectivity mobile networks.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:col-span-6">
            <div className="border border-[#E4DDD0] bg-white p-5">
              <Languages className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
              <h3 className="mt-3 text-sm font-semibold text-[#0F1E2E]">
                Multi-Channel Reminders (Planned)
              </h3>
              <p className="mt-1.5 text-xs leading-relaxed text-[#4A5A6A]">
                Automated dose reminders across WhatsApp, SMS, and PWA push notifications aligned
                with the patient’s preferred language.
              </p>
            </div>
            <div className="border border-[#E4DDD0] bg-white p-5">
              <ShieldCheck className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
              <h3 className="mt-3 text-sm font-semibold text-[#0F1E2E]">
                Offline Schedule &amp; Sync (Planned)
              </h3>
              <p className="mt-1.5 text-xs leading-relaxed text-[#4A5A6A]">
                Previously synchronized medication schedules and approved summaries remain accessible
                offline; reminder responses queue locally and sync without duplicates when online.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="bg-[#0F1E2E] text-[#FAF7F2]">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-6 px-4 py-14 sm:px-6 md:flex-row md:items-center lg:px-8">
          <div>
            <h2 className="font-editorial text-3xl sm:text-4xl">
              See how NidanFlow fits your consultation room.
            </h2>
            <p className="mt-2 max-w-xl text-sm text-[#CBD5E1]">
              Sign in to your clinic portal or register your practice to explore the clinical
              workspace.
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <OpenClinicalWorkspaceButton className="bg-[#0F766E] px-5 py-3 text-sm font-medium text-white hover:bg-[#0D5E58]">
              Open Clinical Workspace
            </OpenClinicalWorkspaceButton>
            <Link
              to="/for-clinics"
              className="border border-[#FAF7F2]/30 px-5 py-3 text-sm font-medium text-[#FAF7F2] hover:bg-white/10"
            >
              For Clinics
            </Link>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
