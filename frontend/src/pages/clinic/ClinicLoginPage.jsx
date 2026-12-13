import { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { AlertCircle, Eye, EyeOff, Loader2 } from 'lucide-react';
import { ClinicPortalLayout } from '../../components/clinic/ClinicPortalLayout';
import { useAuth } from '../../context/AuthContext';
import { resolveLoginPageRedirect } from '../../utils/workspaceNavigation';

export function ClinicLoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { login, isAuthenticated, isRestoring } = useAuth();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const from = location.state?.from?.pathname || '/clinic/dashboard';
  const existingRedirect = resolveLoginPageRedirect({
    isAuthenticated,
    isRestoring,
    fromPathname: location.state?.from?.pathname,
  });
  if (existingRedirect) {
    return <Navigate to={existingRedirect} replace />;
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError('');
    const nextErrors = {};
    if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      nextErrors.email = 'Enter a valid clinic email address.';
    }
    if (!password) {
      nextErrors.password = 'Enter your password.';
    }
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;

    setIsSubmitting(true);
    try {
      await login({ email: email.trim(), password, rememberMe });
      navigate(from, { replace: true });
    } catch (err) {
      setSubmitError(err.message || 'Unable to sign in.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <ClinicPortalLayout
      title="Sign in to your clinic"
      subtitle="Access clinic-scoped consultations, clinician approvals, and verified tenant permissions."
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-5">
        {submitError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 border border-red-200 bg-red-50 p-3.5 text-xs text-red-800"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-700" aria-hidden="true" />
            <span>{submitError}</span>
          </div>
        )}

        <div>
          <label
            htmlFor="login-email"
            className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
          >
            Work Email
          </label>
          <input
            id="login-email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="doctor@clinic.in"
            className="mt-1.5 w-full border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
          />
          {errors.email && <p className="mt-1 text-xs text-red-700">{errors.email}</p>}
        </div>

        <div>
          <div className="flex items-center justify-between">
            <label
              htmlFor="login-password"
              className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
            >
              Password
            </label>
            <Link
              to="/clinic/forgot-password"
              className="text-xs font-medium text-[#0F766E] hover:underline"
            >
              Forgot password?
            </Link>
          </div>
          <div className="relative mt-1.5">
            <input
              id="login-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full border border-[#E4DDD0] bg-[#FAF7F2] py-2.5 pr-10 pl-3.5 text-sm focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
            <button
              type="button"
              aria-label={showPassword ? 'Hide password' : 'Show password'}
              onClick={() => setShowPassword((prev) => !prev)}
              className="absolute inset-y-0 right-0 flex items-center px-3 text-[#4A5A6A] hover:text-[#0F1E2E]"
            >
              {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>
          {errors.password && <p className="mt-1 text-xs text-red-700">{errors.password}</p>}
        </div>

        <label className="flex cursor-pointer items-center gap-2 text-sm text-[#4A5A6A]">
          <input
            type="checkbox"
            checked={rememberMe}
            onChange={(e) => setRememberMe(e.target.checked)}
            className="h-4 w-4 border-[#E4DDD0] text-[#0F766E] focus:ring-[#0F766E]"
          />
          <span>Remember this device for 30 days</span>
        </label>

        <button
          type="submit"
          disabled={isSubmitting}
          className="inline-flex w-full cursor-pointer items-center justify-center gap-2 bg-[#0F766E] px-5 py-3 text-sm font-medium text-white transition-colors hover:bg-[#0D5E58] disabled:opacity-60"
        >
          {isSubmitting && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
          <span>{isSubmitting ? 'Signing In…' : 'Sign In'}</span>
        </button>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E4DDD0] pt-4 text-xs text-[#4A5A6A]">
          <span>
            New clinic?{' '}
            <Link to="/clinic/register" className="font-medium text-[#0F766E] hover:underline">
              Register your clinic
            </Link>
          </span>
          <Link to="/clinic/dashboard" className="font-medium text-[#4A5A6A] hover:text-[#0F1E2E]">
            Clinic Dashboard →
          </Link>
        </div>
      </form>
    </ClinicPortalLayout>
  );
}
