import { Link } from 'react-router-dom';
import { Lock } from 'lucide-react';
import { ClinicPortalLayout } from '../../components/clinic/ClinicPortalLayout';

export function ClinicDashboardGatePage() {
  return (
    <ClinicPortalLayout
      title="Clinic dashboard locked"
      subtitle="Protected clinic records and multi-tenant workflows require verified backend authentication."
    >
      <div className="space-y-5 py-4">
        <div className="inline-flex h-11 w-11 items-center justify-center border border-amber-300 bg-amber-50 text-amber-800">
          <Lock className="h-5 w-5" aria-hidden="true" />
        </div>
        <h2 className="font-editorial text-2xl text-[#0F1E2E]">
          Authentication setup in progress
        </h2>
        <p className="text-sm leading-relaxed text-[#4A5A6A]">
          Unauthenticated access to <code className="text-[#0F1E2E]">/clinic/dashboard</code> is
          blocked by design. Once the <code className="text-[#0F1E2E]">/api/v1/auth</code> verifier
          and clinic membership checks are enabled, signed-in clinic administrators and doctors will
          access their tenant-scoped dashboard here.
        </p>

        <div className="flex flex-wrap gap-3 pt-2">
          <Link
            to="/clinic/login"
            className="bg-[#0F766E] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#0D5E58]"
          >
            Go to Clinic Login
          </Link>
          <Link
            to="/clinic/register"
            className="border border-[#E4DDD0] bg-[#FAF7F2] px-5 py-2.5 text-sm font-medium text-[#0F1E2E] hover:border-[#0F766E]"
          >
            Register Clinic
          </Link>
          <Link
            to="/workspace"
            className="border border-[#E4DDD0] bg-white px-5 py-2.5 text-sm font-medium text-[#0F766E] hover:border-[#0F766E]"
          >
            Open R1 Consultation Prototype
          </Link>
        </div>
      </div>
    </ClinicPortalLayout>
  );
}
