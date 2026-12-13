import { Link } from 'react-router-dom';
import { ArrowLeft, ShieldCheck, Stethoscope } from 'lucide-react';

export function ClinicPortalLayout({ title, subtitle, children }) {
  return (
    <div className="min-h-screen bg-[#FAF7F2] text-[#0F1E2E] flex flex-col">
      <header className="border-b border-[#E4DDD0] bg-[#FAF7F2]">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6 lg:px-8">
          <Link to="/" className="flex items-center gap-2.5 text-[#0F1E2E]">
            <span className="flex h-8 w-8 items-center justify-center border border-[#0F766E]/25 bg-[#E6EFEA] text-[#0F766E]">
              <Stethoscope className="h-4 w-4" aria-hidden="true" />
            </span>
            <span className="font-editorial text-2xl">NidanFlow</span>
            <span className="ml-1 border-l border-[#E4DDD0] pl-2.5 text-xs font-medium uppercase tracking-wider text-[#5F7A6E]">
              Clinic Portal
            </span>
          </Link>

          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-[#4A5A6A] hover:text-[#0F1E2E]"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back to Public Site</span>
          </Link>
        </div>
      </header>

      <main className="mx-auto grid w-full max-w-6xl flex-1 grid-cols-1 gap-10 px-4 py-10 sm:px-6 lg:grid-cols-12 lg:py-14 lg:px-8">
        <div className="flex flex-col justify-between lg:col-span-5">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0F766E]">
              Clinic Administration
            </p>
            <h1 className="font-editorial mt-3 text-3xl leading-tight text-[#0F1E2E] sm:text-4xl">
              {title}
            </h1>
            <p className="mt-3 text-sm leading-relaxed text-[#4A5A6A]">{subtitle}</p>
          </div>

          <div className="mt-8 border border-[#E4DDD0] bg-[#F2EDE3] p-5 text-xs text-[#4A5A6A]">
            <div className="flex items-center gap-2 font-semibold text-[#0F1E2E]">
              <ShieldCheck className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
              <span>Authentication Boundary</span>
            </div>
            <p className="mt-2 leading-relaxed">
              Clinic portal authentication contracts (<code className="text-[#0F1E2E]">/api/v1/auth</code>)
              are prepared. Protected clinic dashboards remain locked until backend identity
              verification is enabled.
            </p>
            <div className="mt-3 flex flex-wrap gap-4 text-xs">
              <Link to="/about" className="font-medium text-[#0F766E] hover:underline">
                Privacy &amp; Safety
              </Link>
              <Link to="/contact" className="font-medium text-[#0F766E] hover:underline">
                Support
              </Link>
              <Link to="/workspace" className="font-medium text-[#0F766E] hover:underline">
                Open R1 Prototype
              </Link>
            </div>
          </div>
        </div>

        <div className="lg:col-span-7">
          <div className="border border-[#E4DDD0] bg-white p-6 sm:p-8">{children}</div>
        </div>
      </main>
    </div>
  );
}
