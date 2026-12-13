import { Component } from 'react';
import { AlertCircle, ArrowLeft, RefreshCw } from 'lucide-react';

/**
 * Defensive React Error Boundary preventing uncaught workflow exceptions
 * from turning the application into a blank white screen.
 * Never renders stack traces, tokens, or internal server details.
 */
export class WorkflowErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error) {
    // Log minimal error name/message only; never log clinical payloads or tokens.
    if (typeof console !== 'undefined' && console.error) {
      console.error('WorkflowErrorBoundary caught error:', error?.name || 'Error');
    }
  }

  handleRetry = () => {
    this.setState({ hasError: false });
  };

  handleReturn = () => {
    this.setState({ hasError: false });
    if (typeof window !== 'undefined') {
      window.location.assign('/clinic/dashboard');
    }
  };

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-screen items-center justify-center bg-[#FAF7F2] px-4 py-10 text-[#0F1E2E]">
          <div
            role="alert"
            className="w-full max-w-md rounded-2xl border border-[#E4DDD0] bg-white p-7 shadow-xs"
          >
            <div className="flex items-center gap-2.5 text-amber-800">
              <AlertCircle className="h-5 w-5 shrink-0" aria-hidden="true" />
              <h1 className="text-lg font-semibold text-[#0F1E2E]">
                Something went wrong in this screen
              </h1>
            </div>
            <p className="mt-2.5 text-sm leading-relaxed text-[#4A5A6A]">
              An unexpected display error interrupted the current step. Your saved server records
              remain safe. You can retry or return to the Clinic Dashboard.
            </p>
            <div className="mt-6 flex flex-wrap gap-3">
              <button
                type="button"
                onClick={this.handleRetry}
                className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#0F766E] px-4 py-2.5 text-sm font-semibold text-white hover:bg-teal-800"
              >
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                <span>Try Again</span>
              </button>
              <button
                type="button"
                onClick={this.handleReturn}
                className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[#D8D0C2] bg-white px-4 py-2.5 text-sm font-medium text-[#0F1E2E] hover:bg-[#FAF7F2]"
              >
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                <span>Clinic Dashboard</span>
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
