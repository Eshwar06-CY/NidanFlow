import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Building2, LogOut, ShieldCheck, Stethoscope } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';

export function ClinicDashboardPage() {
  const navigate = useNavigate();
  const { user, memberships, activeClinicId, activeRole, permissions, selectClinic, logout } =
    useAuth();
  const [switchError, setSwitchError] = useState('');
  const [isSwitching, setIsSwitching] = useState(false);

  const activeMembership = memberships.find((m) => m.clinic_id === activeClinicId);

  const handleClinicChange = async (clinicId) => {
    setSwitchError('');
    setIsSwitching(true);
    try {
      await selectClinic(clinicId);
    } catch (err) {
      setSwitchError(err.message);
    } finally {
      setIsSwitching(false);
    }
  };

  const handleLogout = async () => {
    await logout();
    navigate('/clinic/login', { replace: true });
  };

  return (
    <div className="min-h-screen bg-[#FAF7F2] text-[#0F1E2E]">
      <header className="border-b border-[#E4DDD0] bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <span className="flex h-9 w-9 items-center justify-center border border-[#0F766E]/25 bg-[#E6EFEA] text-[#0F766E]">
              <Stethoscope className="h-4.5 w-4.5" aria-hidden="true" />
            </span>
            <div>
              <span className="font-editorial text-2xl">NidanFlow</span>
              <span className="ml-2 text-xs font-semibold uppercase tracking-wider text-[#0F766E]">
                Authenticated Clinic Portal
              </span>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <Link
              to="/workspace"
              state={{
                clinicId: activeClinicId,
                clinicName: activeMembership?.clinic_name || '',
              }}
              className="bg-[#0F766E] px-4 py-2 text-xs font-medium text-white hover:bg-[#0D5E58]"
            >
              Open Consultation Workspace
            </Link>
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex cursor-pointer items-center gap-1.5 border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2 text-xs font-medium text-[#0F1E2E] hover:border-[#0F766E]"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Sign Out</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-10 sm:px-6 lg:px-8">
        {switchError && (
          <div role="alert" className="border border-red-200 bg-red-50 p-3 text-xs text-red-800">
            {switchError}
          </div>
        )}

        <section className="grid grid-cols-1 gap-6 md:grid-cols-12">
          <div className="border border-[#E4DDD0] bg-white p-6 md:col-span-7">
            <p className="text-xs font-semibold uppercase tracking-wider text-[#0F766E]">
              Verified Identity
            </p>
            <h1 className="font-editorial mt-2 text-3xl text-[#0F1E2E]">{user?.full_name}</h1>
            <p className="mt-1 text-sm text-[#4A5A6A]">{user?.email}</p>

            <div className="mt-6 border-t border-[#E4DDD0] pt-4">
              <label
                htmlFor="active-clinic-select"
                className="block text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]"
              >
                Active Clinic Context (Server-Verified)
              </label>
              <div className="mt-2 flex flex-wrap items-center gap-3">
                <select
                  id="active-clinic-select"
                  disabled={isSwitching || memberships.length === 0}
                  value={activeClinicId}
                  onChange={(e) => handleClinicChange(e.target.value)}
                  className="border border-[#E4DDD0] bg-[#FAF7F2] px-3.5 py-2 text-sm text-[#0F1E2E] focus:border-[#0F766E] focus:outline-none"
                >
                  {memberships.map((m) => (
                    <option key={m.clinic_id} value={m.clinic_id}>
                      {m.clinic_name} ({m.role})
                    </option>
                  ))}
                </select>
                {activeRole && (
                  <span className="border border-[#0F766E]/30 bg-[#E6EFEA] px-2.5 py-1 text-xs font-semibold text-[#0F766E]">
                    Role: {activeRole}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="border border-[#E4DDD0] bg-white p-6 md:col-span-5">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
              <ShieldCheck className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
              <span>Active Permissions</span>
            </div>
            <p className="mt-2 text-xs text-[#4A5A6A]">
              Derived server-side from your verified membership in{' '}
              <strong>{activeMembership?.clinic_name || 'this clinic'}</strong>:
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {permissions.map((perm) => (
                <span
                  key={perm}
                  className="border border-[#E4DDD0] bg-[#FAF7F2] px-2 py-0.5 text-[11px] font-medium text-[#0F1E2E]"
                >
                  {perm}
                </span>
              ))}
            </div>
          </div>
        </section>

        <section className="border border-[#E4DDD0] bg-[#F2EDE3] p-6">
          <div className="flex items-center gap-2 text-sm font-semibold text-[#0F1E2E]">
            <Building2 className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
            <span>Clinic Operations Scope</span>
          </div>
          <p className="mt-2 text-sm text-[#4A5A6A]">
            Your session is authenticated with a 15-minute JWT access token and rotating HttpOnly
            refresh cookie. You can launch the{' '}
            <Link to="/workspace" className="font-medium text-[#0F766E] underline">
              Release 1 Clinical Workspace
            </Link>{' '}
            now; persistent clinic patient registries and appointment workflows are scheduled for
            subsequent work packages.
          </p>
        </section>
      </main>
    </div>
  );
}
