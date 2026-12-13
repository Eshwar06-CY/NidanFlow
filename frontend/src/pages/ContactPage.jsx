import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, Mail, ShieldAlert } from 'lucide-react';
import { PublicLayout } from '../components/public/PublicLayout';

const ENQUIRY_TYPES = [
  'Clinic enquiry',
  'Product demonstration enquiry',
  'General contact',
];

export function ContactPage() {
  const [form, setForm] = useState({
    enquiryType: ENQUIRY_TYPES[0],
    name: '',
    clinicName: '',
    email: '',
    languages: 'Kannada & English',
    message: '',
  });
  const [errors, setErrors] = useState({});
  const [deliveryNotice, setDeliveryNotice] = useState(false);

  const handleSubmit = (e) => {
    e.preventDefault();
    const nextErrors = {};
    if (!form.name.trim()) nextErrors.name = 'Please enter your name.';
    if (!form.clinicName.trim()) {
      nextErrors.clinicName = 'Please enter your clinic or practice name.';
    }
    if (!form.email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())) {
      nextErrors.email = 'Please enter a valid work email.';
    }
    if (!form.message.trim()) nextErrors.message = 'Please share a brief note about your enquiry.';

    setErrors(nextErrors);
    if (Object.keys(nextErrors).length === 0) {
      setDeliveryNotice(true);
    } else {
      setDeliveryNotice(false);
    }
  };

  return (
    <PublicLayout>
      <section className="mx-auto grid max-w-5xl grid-cols-1 gap-12 px-4 py-16 sm:px-6 lg:grid-cols-12 lg:px-8">
        <div className="lg:col-span-5">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
            Contact &amp; Clinic Enquiries
          </p>
          <h1 className="font-editorial mt-4 text-4xl text-[#0F1E2E]">
            Let’s talk about your outpatient workflow.
          </h1>
          <p className="mt-4 text-sm leading-relaxed text-[#4A5A6A]">
            Reach out for a clinic rollout discussion, a guided product demonstration, or general
            questions about NidanFlow’s multilingual documentation and clinical safety gates.
          </p>

          <div className="mt-8 border border-[#E4DDD0] bg-[#F2EDE3] p-5 text-xs text-[#4A5A6A]">
            <div className="flex items-center gap-2 font-semibold text-[#0F1E2E]">
              <Mail className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
              <span>Privacy Reminder</span>
            </div>
            <p className="mt-2 leading-relaxed">
              Please do not include real patient names, phone numbers, or medical records in this
              enquiry form.
            </p>
          </div>
        </div>

        <div className="border border-[#E4DDD0] bg-white p-6 sm:p-8 lg:col-span-7">
          {deliveryNotice && (
            <div
              role="status"
              className="mb-6 border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
            >
              <div className="flex items-start gap-2.5">
                <ShieldAlert className="mt-0.5 h-4.5 w-4.5 shrink-0 text-amber-800" aria-hidden="true" />
                <div className="space-y-2">
                  <p className="font-semibold">
                    Automated enquiry delivery is not configured in this environment.
                  </p>
                  <p className="text-xs leading-relaxed text-amber-900">
                    Your <strong>{form.enquiryType}</strong> details passed local validation, but no
                    message was transmitted or stored on the server. To evaluate NidanFlow directly,
                    you can register or sign in to the Clinic Portal.
                  </p>
                  <div className="flex flex-wrap gap-3 pt-1 text-xs font-medium">
                    <Link to="/clinic/register" className="text-[#0F766E] underline">
                      Register a Clinic
                    </Link>
                    <Link to="/clinic/login" className="text-[#0F766E] underline">
                      Clinic Sign In
                    </Link>
                  </div>
                </div>
              </div>
            </div>
          )}

          <form onSubmit={handleSubmit} noValidate className="space-y-4">
            <div>
              <label
                htmlFor="contact-type"
                className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
              >
                Enquiry Type
              </label>
              <select
                id="contact-type"
                value={form.enquiryType}
                onChange={(e) => setForm({ ...form, enquiryType: e.target.value })}
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              >
                {ENQUIRY_TYPES.map((type) => (
                  <option key={type} value={type}>
                    {type}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="contact-name"
                className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
              >
                Your Name
              </label>
              <input
                id="contact-name"
                type="text"
                value={form.name}
                aria-invalid={Boolean(errors.name)}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
              {errors.name && (
                <p role="alert" className="mt-1 flex items-center gap-1 text-xs text-red-700">
                  <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{errors.name}</span>
                </p>
              )}
            </div>

            <div>
              <label
                htmlFor="contact-clinic"
                className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
              >
                Clinic / Practice Name
              </label>
              <input
                id="contact-clinic"
                type="text"
                value={form.clinicName}
                aria-invalid={Boolean(errors.clinicName)}
                onChange={(e) => setForm({ ...form, clinicName: e.target.value })}
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
              {errors.clinicName && (
                <p role="alert" className="mt-1 flex items-center gap-1 text-xs text-red-700">
                  <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{errors.clinicName}</span>
                </p>
              )}
            </div>

            <div>
              <label
                htmlFor="contact-email"
                className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
              >
                Work Email
              </label>
              <input
                id="contact-email"
                type="email"
                value={form.email}
                aria-invalid={Boolean(errors.email)}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
              {errors.email && (
                <p role="alert" className="mt-1 flex items-center gap-1 text-xs text-red-700">
                  <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{errors.email}</span>
                </p>
              )}
            </div>

            <div>
              <label
                htmlFor="contact-message"
                className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
              >
                How can we help?
              </label>
              <textarea
                id="contact-message"
                rows={4}
                value={form.message}
                aria-invalid={Boolean(errors.message)}
                onChange={(e) => setForm({ ...form, message: e.target.value })}
                className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
              {errors.message && (
                <p role="alert" className="mt-1 flex items-center gap-1 text-xs text-red-700">
                  <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{errors.message}</span>
                </p>
              )}
            </div>

            <button
              type="submit"
              className="w-full cursor-pointer bg-[#0F766E] px-5 py-3 text-sm font-medium text-white transition-colors hover:bg-[#0D5E58]"
            >
              Validate Enquiry
            </button>
          </form>
        </div>
      </section>
    </PublicLayout>
  );
}
