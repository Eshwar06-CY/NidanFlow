import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, CheckCircle2, Loader2 } from 'lucide-react';
import { ClinicPortalLayout } from '../../components/clinic/ClinicPortalLayout';
import { forgotPassword } from '../../services/authService';

export function ClinicForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submittedMsg, setSubmittedMsg] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError('Please enter a valid work email address.');
      return;
    }
    setError('');
    setIsSubmitting(true);
    try {
      const res = await forgotPassword(email.trim());
      setSubmittedMsg(
        res.message || 'If an account exists for that email, a recovery link has been sent.'
      );
    } catch (err) {
      setError(err.message || 'Unable to process recovery request.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <ClinicPortalLayout
      title="Reset your password"
      subtitle="Enter the work email associated with your clinic account."
    >
      {submittedMsg ? (
        <div className="space-y-4 py-4">
          <div className="inline-flex h-10 w-10 items-center justify-center bg-[#E6EFEA] text-[#0F766E]">
            <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
          </div>
          <h2 className="font-editorial text-2xl text-[#0F1E2E]">Recovery request processed</h2>
          <p className="text-sm leading-relaxed text-[#4A5A6A]">{submittedMsg}</p>
          <p className="text-xs text-[#4A5A6A]">
            Note: External email delivery requires a configured transactional email provider.
          </p>
          <div className="pt-2">
            <Link to="/clinic/login" className="text-sm font-medium text-[#0F766E] hover:underline">
              ← Return to Clinic Login
            </Link>
          </div>
        </div>
      ) : (
        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2.5 border border-red-200 bg-red-50 p-3.5 text-xs text-red-800"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-700" aria-hidden="true" />
              <span>{error}</span>
            </div>
          )}

          <div>
            <label
              htmlFor="forgot-email"
              className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
            >
              Work Email
            </label>
            <input
              id="forgot-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="doctor@clinic.in"
              className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
          </div>

          <button
            type="submit"
            disabled={isSubmitting}
            className="inline-flex w-full cursor-pointer items-center justify-center gap-2 bg-[#0F766E] px-5 py-3 text-sm font-medium text-white transition-colors hover:bg-[#0D5E58] disabled:opacity-60"
          >
            {isSubmitting && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
            <span>{isSubmitting ? 'Submitting…' : 'Send Recovery Link'}</span>
          </button>

          <p className="border-t border-[#E4DDD0] pt-4 text-xs text-[#4A5A6A]">
            Remembered your password?{' '}
            <Link to="/clinic/login" className="font-medium text-[#0F766E] hover:underline">
              Back to Sign In
            </Link>
          </p>
        </form>
      )}
    </ClinicPortalLayout>
  );
}
