import { useState } from 'react';
import { Link, NavLink } from 'react-router-dom';
import { Menu, Stethoscope, X } from 'lucide-react';
import { OpenClinicalWorkspaceButton } from './OpenClinicalWorkspaceButton';

const NAV_ITEMS = [
  { label: 'Product', to: '/product' },
  { label: 'Features', to: '/features' },
  { label: 'For Clinics', to: '/for-clinics' },
  { label: 'About', to: '/about' },
  { label: 'Contact', to: '/contact' },
];

export function PublicLayout({ children }) {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <div className="min-h-screen bg-[#FAF7F2] text-[#0F1E2E] flex flex-col">
      <header className="sticky top-0 z-40 border-b border-[#E4DDD0] bg-[#FAF7F2]/95 backdrop-blur-xs">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6 lg:px-8">
          <Link
            to="/"
            className="flex items-center gap-2.5 text-[#0F1E2E] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#0F766E]"
          >
            <span className="flex h-9 w-9 items-center justify-center border border-[#0F766E]/25 bg-[#E6EFEA] text-[#0F766E]">
              <Stethoscope className="h-4.5 w-4.5" aria-hidden="true" />
            </span>
            <span className="font-editorial text-2xl tracking-tight">NidanFlow</span>
          </Link>

          <nav aria-label="Primary navigation" className="hidden items-center gap-6 md:flex">
            {NAV_ITEMS.map((item) => (
              <NavLink
                key={item.label}
                to={item.to}
                className={({ isActive }) =>
                  `text-sm font-medium transition-colors ${
                    isActive ? 'text-[#0F766E]' : 'text-[#4A5A6A] hover:text-[#0F1E2E]'
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>

          <div className="hidden items-center gap-3 md:flex">
            <Link
              to="/clinic/login"
              className="px-3 py-2 text-sm font-medium text-[#0F1E2E] transition-colors hover:text-[#0F766E]"
            >
              Clinic Login
            </Link>
            <OpenClinicalWorkspaceButton className="bg-[#0F766E] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[#0D5E58]">
              Open Clinical Workspace
            </OpenClinicalWorkspaceButton>
          </div>

          <button
            type="button"
            aria-label={mobileOpen ? 'Close menu' : 'Open menu'}
            aria-expanded={mobileOpen}
            onClick={() => setMobileOpen((prev) => !prev)}
            className="inline-flex h-10 w-10 items-center justify-center border border-[#E4DDD0] bg-white text-[#0F1E2E] md:hidden"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>

        {mobileOpen && (
          <div className="border-t border-[#E4DDD0] bg-[#FAF7F2] px-4 py-4 md:hidden">
            <nav aria-label="Mobile navigation" className="flex flex-col gap-3">
              {NAV_ITEMS.map((item) => (
                <NavLink
                  key={item.label}
                  to={item.to}
                  onClick={() => setMobileOpen(false)}
                  className={({ isActive }) =>
                    `py-1.5 text-sm font-medium ${
                      isActive ? 'text-[#0F766E]' : 'text-[#0F1E2E]'
                    }`
                  }
                >
                  {item.label}
                </NavLink>
              ))}
              <div className="mt-2 flex flex-col gap-2 border-t border-[#E4DDD0] pt-3">
                <Link
                  to="/clinic/login"
                  onClick={() => setMobileOpen(false)}
                  className="border border-[#E4DDD0] bg-white px-4 py-2.5 text-center text-sm font-medium text-[#0F1E2E]"
                >
                  Clinic Login
                </Link>
                <Link
                  to="/clinic/register"
                  onClick={() => setMobileOpen(false)}
                  className="border border-[#E4DDD0] bg-white px-4 py-2.5 text-center text-sm font-medium text-[#0F1E2E]"
                >
                  Register Clinic
                </Link>
                <OpenClinicalWorkspaceButton
                  onBeforeNavigate={() => setMobileOpen(false)}
                  className="bg-[#0F766E] px-4 py-2.5 text-center text-sm font-medium text-white"
                >
                  Open Clinical Workspace
                </OpenClinicalWorkspaceButton>
              </div>
            </nav>
          </div>
        )}
      </header>

      <main className="flex-1">{children}</main>

      <footer className="border-t border-[#E4DDD0] bg-[#F2EDE3]">
        <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 gap-8 md:grid-cols-12">
            <div className="md:col-span-5">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 items-center justify-center border border-[#0F766E]/25 bg-[#E6EFEA] text-[#0F766E]">
                  <Stethoscope className="h-4 w-4" aria-hidden="true" />
                </span>
                <span className="font-editorial text-xl">NidanFlow</span>
              </div>
              <p className="mt-3 max-w-sm text-sm leading-relaxed text-[#4A5A6A]">
                Voice-first clinical documentation and multilingual patient-care communication built
                for outpatient clinics across India.
              </p>
              <p className="mt-3 text-xs text-[#4A5A6A]">
                Clinical decision-support software. Clinician review and sign-off remain mandatory
                for every consultation record and prescription.
              </p>
            </div>

            <div className="md:col-span-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                Platform
              </h3>
              <ul className="mt-3 space-y-2 text-sm">
                <li>
                  <Link to="/product" className="text-[#0F1E2E] hover:text-[#0F766E]">
                    Product Overview
                  </Link>
                </li>
                <li>
                  <Link to="/features" className="text-[#0F1E2E] hover:text-[#0F766E]">
                    Features &amp; Safety
                  </Link>
                </li>
                <li>
                  <Link to="/for-clinics" className="text-[#0F1E2E] hover:text-[#0F766E]">
                    For Clinics
                  </Link>
                </li>
                <li>
                  <Link to="/about" className="text-[#0F1E2E] hover:text-[#0F766E]">
                    About NidanFlow
                  </Link>
                </li>
              </ul>
            </div>

            <div className="md:col-span-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#4A5A6A]">
                Clinic Portal
              </h3>
              <ul className="mt-3 space-y-2 text-sm">
                <li>
                  <OpenClinicalWorkspaceButton className="text-left text-[#0F1E2E] hover:text-[#0F766E]">
                    Clinical Workspace
                  </OpenClinicalWorkspaceButton>
                </li>
                <li>
                  <Link to="/clinic/login" className="text-[#0F1E2E] hover:text-[#0F766E]">
                    Clinic Sign In
                  </Link>
                </li>
                <li>
                  <Link to="/clinic/register" className="text-[#0F1E2E] hover:text-[#0F766E]">
                    Register a Clinic
                  </Link>
                </li>
                <li>
                  <Link to="/contact" className="text-[#0F1E2E] hover:text-[#0F766E]">
                    Contact &amp; Demo Enquiry
                  </Link>
                </li>
              </ul>
            </div>
          </div>

          <div className="mt-10 flex flex-col gap-2 border-t border-[#E4DDD0] pt-6 text-xs text-[#4A5A6A] sm:flex-row sm:items-center sm:justify-between">
            <span>© {new Date().getFullYear()} NidanFlow.</span>
            <span>Kannada · Hindi · Indian English</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
