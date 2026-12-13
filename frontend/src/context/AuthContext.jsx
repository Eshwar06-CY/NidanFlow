import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  clearAccessToken,
  fetchCurrentIdentity,
  loginClinic,
  logoutClinic,
  refreshAuthSession,
  registerClinic,
} from '../services/authService';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [memberships, setMemberships] = useState([]);
  const [activeClinicId, setActiveClinicId] = useState('');
  const [activeRole, setActiveRole] = useState('');
  const [permissions, setPermissions] = useState([]);
  const [isRestoring, setIsRestoring] = useState(true);

  const applyIdentity = useCallback((identityResp) => {
    setUser(identityResp.user || null);
    setMemberships(identityResp.clinic_memberships || []);
    setActiveClinicId(identityResp.active_clinic_id || '');
    setActiveRole(identityResp.active_role || '');
    setPermissions(identityResp.permissions || []);
  }, []);

  const clearAuthState = useCallback(() => {
    clearAccessToken();
    setUser(null);
    setMemberships([]);
    setActiveClinicId('');
    setActiveRole('');
    setPermissions([]);
  }, []);

  const restoreSession = useCallback(async () => {
    setIsRestoring(true);
    try {
      const refreshed = await refreshAuthSession();
      const firstClinic = refreshed.clinic_memberships?.[0]?.clinic_id || '';
      const me = await fetchCurrentIdentity(firstClinic);
      applyIdentity(me);
    } catch {
      clearAuthState();
    } finally {
      setIsRestoring(false);
    }
  }, [applyIdentity, clearAuthState]);

  useEffect(() => {
    restoreSession();
  }, [restoreSession]);

  const login = async ({ email, password, rememberMe }) => {
    const tokenResp = await loginClinic({ email, password, rememberMe });
    const firstClinic = tokenResp.clinic_memberships?.[0]?.clinic_id || '';
    const me = await fetchCurrentIdentity(firstClinic);
    applyIdentity(me);
    return me;
  };

  const register = async (payload) => {
    return registerClinic(payload);
  };

  const selectClinic = async (clinicId) => {
    const me = await fetchCurrentIdentity(clinicId);
    applyIdentity(me);
    return me;
  };

  const verifyOrRefreshSession = useCallback(async () => {
    try {
      const me = await fetchCurrentIdentity(activeClinicId);
      applyIdentity(me);
      return true;
    } catch {
      clearAuthState();
      return false;
    }
  }, [activeClinicId, applyIdentity, clearAuthState]);

  const logout = async ({ revokeAllSessions = false } = {}) => {
    await logoutClinic({ revokeAllSessions });
    clearAuthState();
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        memberships,
        activeClinicId,
        activeRole,
        permissions,
        isAuthenticated: Boolean(user),
        isRestoring,
        login,
        register,
        logout,
        selectClinic,
        restoreSession,
        verifyOrRefreshSession,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider.');
  }
  return ctx;
}
