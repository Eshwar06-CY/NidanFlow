import { Suspense, lazy } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { WorkflowErrorBoundary } from './components/WorkflowErrorBoundary';
import { resolveProtectedClinicRoute } from './utils/workspaceNavigation';
import { LandingPage } from './pages/LandingPage';
import { DashboardPage } from './pages/DashboardPage';

const ProductPage = lazy(() =>
  import('./pages/ProductPage').then((m) => ({ default: m.ProductPage }))
);
const FeaturesPage = lazy(() =>
  import('./pages/FeaturesPage').then((m) => ({ default: m.FeaturesPage }))
);
const AboutPage = lazy(() =>
  import('./pages/AboutPage').then((m) => ({ default: m.AboutPage }))
);
const ForClinicsPage = lazy(() =>
  import('./pages/ForClinicsPage').then((m) => ({ default: m.ForClinicsPage }))
);
const ContactPage = lazy(() =>
  import('./pages/ContactPage').then((m) => ({ default: m.ContactPage }))
);
const ClinicLoginPage = lazy(() =>
  import('./pages/clinic/ClinicLoginPage').then((m) => ({ default: m.ClinicLoginPage }))
);
const ClinicRegisterPage = lazy(() =>
  import('./pages/clinic/ClinicRegisterPage').then((m) => ({ default: m.ClinicRegisterPage }))
);
const ClinicForgotPasswordPage = lazy(() =>
  import('./pages/clinic/ClinicForgotPasswordPage').then((m) => ({
    default: m.ClinicForgotPasswordPage,
  }))
);
const ClinicOnboardingPage = lazy(() =>
  import('./pages/clinic/ClinicOnboardingPage').then((m) => ({
    default: m.ClinicOnboardingPage,
  }))
);
const ClinicDashboardPage = lazy(() =>
  import('./pages/clinic/ClinicDashboardPage').then((m) => ({
    default: m.ClinicDashboardPage,
  }))
);
const PatientPortalPage = lazy(() =>
  import('./pages/patient/PatientPortalPage').then((m) => ({
    default: m.PatientPortalPage,
  }))
);

function PageLoader() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-[#FAF7F2] text-sm text-[#4A5A6A]">
      Loading…
    </div>
  );
}

function ProtectedClinicRoute({ children }) {
  const { isAuthenticated, isRestoring } = useAuth();
  const location = useLocation();
  const outcome = resolveProtectedClinicRoute({ isAuthenticated, isRestoring });

  if (outcome === 'loading') {
    return <PageLoader />;
  }
  if (outcome !== 'allow') {
    return <Navigate to={outcome} state={{ from: location }} replace />;
  }
  return children;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <WorkflowErrorBoundary>
          <Suspense fallback={<PageLoader />}>
            <Routes>
            <Route path="/" element={<LandingPage />} />
            <Route path="/product" element={<ProductPage />} />
            <Route path="/features" element={<FeaturesPage />} />
            <Route path="/about" element={<AboutPage />} />
            <Route path="/for-clinics" element={<ForClinicsPage />} />
            <Route path="/contact" element={<ContactPage />} />
            <Route path="/patient" element={<PatientPortalPage />} />

            <Route path="/clinic/login" element={<ClinicLoginPage />} />
            <Route path="/clinic/register" element={<ClinicRegisterPage />} />
            <Route path="/clinic/forgot-password" element={<ClinicForgotPasswordPage />} />
            <Route path="/clinic/onboarding" element={<ClinicOnboardingPage />} />
            <Route
              path="/clinic/dashboard"
              element={
                <ProtectedClinicRoute>
                  <ClinicDashboardPage />
                </ProtectedClinicRoute>
              }
            />

            <Route path="/workspace" element={<DashboardPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense>
        </WorkflowErrorBoundary>
      </BrowserRouter>
    </AuthProvider>
  );
}
