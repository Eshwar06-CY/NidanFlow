import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, CheckCircle2, Loader2 } from 'lucide-react';
import { ClinicPortalLayout } from '../../components/clinic/ClinicPortalLayout';
import { useAuth } from '../../context/AuthContext';

export function ClinicRegisterPage() {
  const { register } = useAuth();
  const [form, setForm] = useState({
    clinicName: '',
    adminName: '',
    email: '',
    phone: '',
    password: '',
    confirmPassword: '',
    termsAccepted: false,
  });
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [registeredResult, setRegisteredResult] = useState(null);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError('');
    const next = {};
    if (!form.clinicName.trim()) next.clinicName = 'Clinic name is required.';
    if (!form.adminName.trim()) next.adminName = 'Administrator name is required.';
    if (!form.email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())) {
      next.email = 'Valid work email is required.';
    }
    if (!form.phone.trim() || form.phone.replace(/\D/g, '').length < 7) {
      next.phone = 'Valid phone number is required.';
    }
    if (form.password.length < 12) {
      next.password = 'Password must be at least 12 characters.';
    }
    if (form.confirmPassword !== form.password) {
      next.confirmPassword = 'Passwords do not match.';
    }
    if (!form.termsAccepted) {
      next.termsAccepted = 'You must agree to the terms and privacy notice.';
    }

    setErrors(next);
    if (Object.keys(next).length > 0) return;

    setIsSubmitting(true);
    try {
      const res = await register({
        clinicName: form.clinicName.trim(),
        adminName: form.adminName.trim(),
        email: form.email.trim(),
        phone: form.phone.trim(),
        password: form.password,
        termsAccepted: form.termsAccepted,
      });
      setRegisteredResult(res);
    } catch (err) {
      setSubmitError(err.message || 'Registration failed.');
    } finally {
      setIsSubmitting(false);
    }
  };

  if (registeredResult) {
    return (
      <ClinicPortalLayout
        title="Clinic registered"
        subtitle="Your clinic administrator account and initial clinic tenant have been created."
      >
        <div className="space-y-4 py-4">
          <div className="inline-flex h-10 w-10 items-center justify-center bg-[#E6EFEA] text-[#0F766E]">
            <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
          </div>
          <h2 className="font-editorial text-2xl text-[#0F1E2E]">Account ready</h2>
          <p className="text-sm text-[#4A5A6A]">
            Administrator <strong>{registeredResult.email}</strong> has been created with role{' '}
            <strong>{registeredResult.role}</strong>. Sign in to access your clinic dashboard.
          </p>
          <div className="flex flex-wrap gap-3 pt-2">
            <Link
              to="/clinic/login"
              className="bg-[#0F766E] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#0D5E58]"
            >
              Sign In Now
            </Link>
            <Link
              to="/clinic/onboarding"
              className="border border-[#E4DDD0] px-5 py-2.5 text-sm font-medium text-[#0F1E2E] hover:border-[#0F766E]"
            >
              Clinic Onboarding
            </Link>
          </div>
        </div>
      </ClinicPortalLayout>
    );
  }

  return (
    <ClinicPortalLayout
      title="Register your clinic"
      subtitle="Create a clinic administrator account and provision your multi-tenant clinic workspace."
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        {submitError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 border border-red-200 bg-red-50 p-3.5 text-xs text-red-800"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-700" aria-hidden="true" />
            <span>{submitError}</span>
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="reg-clinic" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
              Clinic Name
            </label>
            <input
              id="reg-clinic"
              type="text"
              value={form.clinicName}
              onChange={(e) => setForm({ ...form, clinicName: e.target.value })}
              className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
            {errors.clinicName && <p className="mt-1 text-xs text-red-700">{errors.clinicName}</p>}
          </div>

          <div>
            <label htmlFor="reg-admin" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
              Administrator Name
            </label>
            <input
              id="reg-admin"
              type="text"
              value={form.adminName}
              onChange={(e) => setForm({ ...form, adminName: e.target.value })}
              className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
            {errors.adminName && <p className="mt-1 text-xs text-red-700">{errors.adminName}</p>}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="reg-email" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
              Work Email
            </label>
            <input
              id="reg-email"
              type="email"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
              className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
            {errors.email && <p className="mt-1 text-xs text-red-700">{errors.email}</p>}
          </div>

          <div>
            <label htmlFor="reg-phone" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
              Phone Number
            </label>
            <input
              id="reg-phone"
              type="tel"
              value={form.phone}
              onChange={(e) => setForm({ ...form, phone: e.target.value })}
              placeholder="+91 98XXXXXXXX"
              className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
            {errors.phone && <p className="mt-1 text-xs text-red-700">{errors.phone}</p>}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="reg-password" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
              Password (min 12 chars)
            </label>
            <input
              id="reg-password"
              type="password"
              autoComplete="new-password"
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
              className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
            {errors.password && <p className="mt-1 text-xs text-red-700">{errors.password}</p>}
          </div>

          <div>
            <label htmlFor="reg-confirm" className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
              Confirm Password
            </label>
            <input
              id="reg-confirm"
              type="password"
              autoComplete="new-password"
              value={form.confirmPassword}
              onChange={(e) => setForm({ ...form, confirmPassword: e.target.value })}
              className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
            {errors.confirmPassword && (
              <p className="mt-1 text-xs text-red-700">{errors.confirmPassword}</p>
            )}
          </div>
        </div>

        <div>
          <label className="flex cursor-pointer items-start gap-2.5 text-xs text-[#4A5A6A]">
            <input
              type="checkbox"
              checked={form.termsAccepted}
              onChange={(e) => setForm({ ...form, termsAccepted: e.target.checked })}
              className="mt-0.5 h-4 w-4 border-[#E4DDD0] text-[#0F766E]"
            />
            <span>
              I agree to the NidanFlow Terms of Service and Privacy Notice, and confirm no real
              patient data will be entered into this prototype.
            </span>
          </label>
          {errors.termsAccepted && (
            <p className="mt-1 text-xs text-red-700">{errors.termsAccepted}</p>
          )}
        </div>

        <button
          type="submit"
          disabled={isSubmitting}
          className="inline-flex w-full cursor-pointer items-center justify-center gap-2 bg-[#0F766E] px-5 py-3 text-sm font-medium text-white transition-colors hover:bg-[#0D5E58] disabled:opacity-60"
        >
          {isSubmitting && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
          <span>{isSubmitting ? 'Creating Account…' : 'Create Clinic Account'}</span>
        </button>

        <p className="border-t border-[#E4DDD0] pt-4 text-xs text-[#4A5A6A]">
          Already registered?{' '}
          <Link to="/clinic/login" className="font-medium text-[#0F766E] hover:underline">
            Sign in
          </Link>
        </p>
      </form>
    </ClinicPortalLayout>
  );
}
