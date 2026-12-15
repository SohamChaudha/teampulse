import { createContext, useCallback, useEffect, useState } from 'react';
import { getCurrentUser, loginUser, logoutUser, registerUser } from '../api/authApi.js';
import { ERROR_KINDS, setUnauthorizedHandler } from '../api/client.js';

export const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [initializing, setInitializing] = useState(true);
  const [authNotice, setAuthNotice] = useState(null);

  const clearSession = useCallback(() => {
    setUser(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  const hydrateSession = useCallback(async () => {
    setInitializing(true);
    try {
      const profile = await getCurrentUser();
      setUser(profile);
      setAuthNotice(null);
    } catch (error) {
      setUser(null);
      if (error?.kind === ERROR_KINDS.ENDPOINT_UNAVAILABLE || error?.kind === ERROR_KINDS.NETWORK_OR_SERVER) {
        setAuthNotice(error);
      } else {
        setAuthNotice(null);
      }
    } finally {
      setInitializing(false);
    }
  }, []);

  useEffect(() => {
    hydrateSession();
  }, [hydrateSession]);

  const login = useCallback(async (credentials) => {
    const response = await loginUser(credentials);
    if (response?.user) {
      setUser(response.user);
      return response.user;
    }
    if (response?.user_id && response?.role) {
      setUser(response);
      return response;
    }
    const profile = await getCurrentUser();
    setUser(profile);
    return profile;
  }, []);

  const register = useCallback(async ({ full_name, email, password }) => {
    return registerUser({ full_name, email, password });
  }, []);

  const logout = useCallback(async () => {
    try {
      await logoutUser();
    } catch {
      // Clear local session state even if logout endpoint is unavailable in Phase 2.
    } finally {
      clearSession();
    }
  }, [clearSession]);

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: Boolean(user),
        initializing,
        authNotice,
        login,
        register,
        logout,
        refreshProfile: hydrateSession,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
