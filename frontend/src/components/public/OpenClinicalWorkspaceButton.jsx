import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { ROUTES, resolveClinicalWorkspaceTarget } from '../../utils/workspaceNavigation';

export function OpenClinicalWorkspaceButton({
  className = '',
  children = 'Open Clinical Workspace',
  onBeforeNavigate,
}) {
  const navigate = useNavigate();
  const { isAuthenticated, isRestoring, verifyOrRefreshSession } = useAuth();
  const [isChecking, setIsChecking] = useState(false);

  const handleClick = async () => {
    if (isChecking || isRestoring) return;
    setIsChecking(true);
    try {
      const target = await resolveClinicalWorkspaceTarget({
        isAuthenticated,
        verifyOrRefreshSession,
      });
      if (onBeforeNavigate) {
        onBeforeNavigate();
      }
      if (target === ROUTES.CLINIC_LOGIN) {
        navigate(target, { state: { from: { pathname: ROUTES.CLINIC_DASHBOARD } } });
      } else {
        navigate(target);
      }
    } finally {
      setIsChecking(false);
    }
  };

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={isChecking || isRestoring}
      className={`cursor-pointer disabled:cursor-wait disabled:opacity-75 ${className}`}
    >
      {isChecking ? 'Checking session…' : children}
    </button>
  );
}
