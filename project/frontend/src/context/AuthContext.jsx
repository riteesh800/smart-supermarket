import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import { api } from '../services/api';

const AuthContext = createContext({
  user: null,
  token: null,
  isLoggedIn: false,
  loading: true,
  oauthNotice: null,
  login: async () => {},
  register: async () => {},
  loginWithGoogle: async () => {},
  linkAccount: async () => {},
  updateProfile: async () => {},
  changePassword: async () => {},
  forgotPassword: async () => {},
  resetPassword: async () => {},
  clearOauthNotice: () => {},
  logout: async () => {},
  logoutAll: async () => {},
  updateUserState: async () => {},
});

const TOKEN_KEY = 'smartmart_token';
const USER_KEY = 'smartmart_user';

function readInitialAuthParams() {
  const searchParams = new URLSearchParams(window.location.search);
  const authStatus = searchParams.get('auth_status');
  const authToken = searchParams.get('auth_token');
  const authMessage = searchParams.get('message');
  const authEmail = searchParams.get('email');
  const authTicket = searchParams.get('ticket');
  const resetToken = searchParams.get('reset_token');

  if (!authStatus && !resetToken) {
    return null;
  }

  return {
    authStatus,
    authToken,
    authMessage,
    authEmail,
    authTicket,
    resetToken,
    cleanUrl: window.location.pathname || '/',
  };
}

async function fetchMeWithRetry(sessionToken) {
  try {
    return await api.getMe(sessionToken);
  } catch (err) {
    // Only skip retry on explicit unauthorized (401) responses
    if (err.status === 401) {
      throw err;
    }
    await new Promise((resolve) => setTimeout(resolve, 1500));
    return api.getMe(sessionToken);
  }
}

export function AuthProvider({ children, onAuthStateChange }) {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY));
  const [user, setUser] = useState(() => {
    try {
      const stored = localStorage.getItem(USER_KEY);
      return stored ? JSON.parse(stored) : null;
    } catch {
      return null;
    }
  });
  const [loading, setLoading] = useState(true);
  const [oauthNotice, setOauthNotice] = useState(null);

  // Ref keeps latest callback without re-triggering the mount effect loop
  const onAuthStateChangeRef = useRef(onAuthStateChange);
  onAuthStateChangeRef.current = onAuthStateChange;

  // Capture query params synchronously once so React StrictMode double-mount never loses them
  const initialParamsRef = useRef(undefined);
  if (initialParamsRef.current === undefined) {
    initialParamsRef.current = readInitialAuthParams();
  }

  useEffect(() => {
    let cancelled = false;
    const params = initialParamsRef.current;

    if (params) {
      // Strip sensitive OAuth / reset parameters from browser address bar
      if (window.location.search) {
        window.history.replaceState({}, document.title, params.cleanUrl);
      }

      if (params.resetToken) {
        setOauthNotice({
          type: 'reset_password',
          token: params.resetToken,
        });
        setLoading(false);
        return () => { cancelled = true; };
      }

      if (params.authStatus === 'success' && params.authToken) {
        setToken(params.authToken);
        localStorage.setItem(TOKEN_KEY, params.authToken);

        fetchMeWithRetry(params.authToken)
          .then((res) => {
            if (cancelled) return;
            if (res.user) {
              setUser(res.user);
              localStorage.setItem(USER_KEY, JSON.stringify(res.user));
              if (onAuthStateChangeRef.current) {
                onAuthStateChangeRef.current('login', res.user);
              }
            }
          })
          .catch((err) => {
            if (cancelled) return;
            localStorage.removeItem(TOKEN_KEY);
            localStorage.removeItem(USER_KEY);
            setToken(null);
            setUser(null);
            setOauthNotice({
              type: 'error',
              message: err?.message || 'Google sign-in completed, but your session could not be loaded. Please try again.',
            });
          })
          .finally(() => {
            if (!cancelled) setLoading(false);
          });

        return () => { cancelled = true; };
      }

      if (params.authStatus === 'linking_required') {
        setOauthNotice({
          type: 'linking_required',
          email: params.authEmail || '',
          ticket: params.authTicket || '',
        });
        setLoading(false);
        return () => { cancelled = true; };
      }

      if (params.authStatus === 'config_required') {
        setOauthNotice({
          type: 'config_required',
          message: params.authMessage || 'Google OAuth is not configured on the backend. Please set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.',
        });
        setLoading(false);
        return () => { cancelled = true; };
      }

      if (params.authStatus === 'error') {
        setOauthNotice({
          type: 'error',
          message: params.authMessage || 'Google authentication failed. Please try again.',
        });
        setLoading(false);
        return () => { cancelled = true; };
      }
    }

    // Standard session restoration from stored token
    const savedToken = localStorage.getItem(TOKEN_KEY);
    if (!savedToken) {
      setLoading(false);
      return () => { cancelled = true; };
    }

    fetchMeWithRetry(savedToken)
      .then((res) => {
        if (cancelled) return;
        if (res.user) {
          setUser(res.user);
          localStorage.setItem(USER_KEY, JSON.stringify(res.user));
          if (onAuthStateChangeRef.current) {
            onAuthStateChangeRef.current('login', res.user);
          }
        }
      })
      .catch((err) => {
        if (cancelled) return;
        // Only wipe credentials if server explicitly rejects token as invalid/expired
        if (err && err.status === 401) {
          localStorage.removeItem(TOKEN_KEY);
          localStorage.removeItem(USER_KEY);
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => { cancelled = true; };
  }, []);

  const persistAuth = useCallback((action, newToken, newUser) => {
    setToken(newToken);
    setUser(newUser);
    localStorage.setItem(TOKEN_KEY, newToken);
    localStorage.setItem(USER_KEY, JSON.stringify(newUser));
    if (onAuthStateChangeRef.current) {
      onAuthStateChangeRef.current(action, newUser);
    }
    return newUser;
  }, []);

  const login = useCallback(async (email, password) => {
    const res = await api.login(email, password);
    if (res.token && res.user) {
      return persistAuth('login', res.token, res.user);
    }
    throw new Error(res.message || 'Login failed');
  }, [persistAuth]);

  const register = useCallback(async (name, email, password, confirmPassword) => {
    const res = await api.register(name, email, password, confirmPassword);
    if (res.token && res.user) {
      return persistAuth('register', res.token, res.user);
    }
    throw new Error(res.message || 'Registration failed');
  }, [persistAuth]);

  const loginWithGoogle = useCallback(async (email, name, avatarUrl, idToken) => {
    const res = await api.loginGoogle(email, name, avatarUrl, idToken);
    if (res.status === 'linking_required') {
      setOauthNotice({
        type: 'linking_required',
        email: res.email || email || '',
        ticket: res.ticket || '',
      });
      return null;
    }
    if (res.token && res.user) {
      return persistAuth('login', res.token, res.user);
    }
    throw new Error(res.message || 'Google Sign-In failed');
  }, [persistAuth]);

  const linkAccount = useCallback(async (ticket, password) => {
    const res = await api.linkGoogleAccount(ticket, password);
    if (res.token && res.user) {
      setOauthNotice(null);
      return persistAuth('login', res.token, res.user);
    }
    throw new Error(res.message || 'Account linking failed');
  }, [persistAuth]);

  const updateProfile = useCallback(async (name) => {
    if (!token) throw new Error('Not authenticated.');
    const res = await api.updateProfile(name, token);
    if (res.user) {
      setUser(res.user);
      localStorage.setItem(USER_KEY, JSON.stringify(res.user));
      return res.user;
    }
    throw new Error(res.message || 'Could not update profile');
  }, [token]);

  const changePassword = useCallback(async (currentPassword, newPassword) => {
    if (!token) throw new Error('Not authenticated.');
    const res = await api.changePassword(currentPassword, newPassword, token);
    if (res.user) {
      setUser(res.user);
      localStorage.setItem(USER_KEY, JSON.stringify(res.user));
    }
    return res;
  }, [token]);

  const forgotPassword = useCallback(async (email) => {
    return api.forgotPassword(email);
  }, []);

  const resetPassword = useCallback(async (resetToken, newPassword) => {
    return api.resetPassword(resetToken, newPassword);
  }, []);

  const clearOauthNotice = useCallback(() => {
    setOauthNotice(null);
  }, []);

  const logout = useCallback(async () => {
    try {
      if (token) {
        await api.logout(token).catch(() => {});
      }
    } finally {
      setToken(null);
      setUser(null);
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
      if (onAuthStateChangeRef.current) {
        onAuthStateChangeRef.current('logout', null);
      }
    }
  }, [token]);

  const logoutAll = useCallback(async () => {
    try {
      if (token) {
        await api.logoutAll(token);
      }
    } finally {
      setToken(null);
      setUser(null);
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
      if (onAuthStateChangeRef.current) {
        onAuthStateChangeRef.current('logout', null);
      }
    }
  }, [token]);

  const updateUserState = useCallback(async (partialState) => {
    if (!user || !token) return;
    try {
      const res = await api.saveUserState(partialState, token);
      if (res.state_data) {
        const updatedUser = { ...user, state_data: res.state_data };
        setUser(updatedUser);
        localStorage.setItem(USER_KEY, JSON.stringify(updatedUser));
      }
    } catch (err) {
      console.warn('Could not save user state remotely:', err);
    }
  }, [user, token]);

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isLoggedIn: Boolean(user && token),
        loading,
        oauthNotice,
        login,
        register,
        loginWithGoogle,
        linkAccount,
        updateProfile,
        changePassword,
        forgotPassword,
        resetPassword,
        clearOauthNotice,
        logout,
        logoutAll,
        updateUserState,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}

export default AuthContext;
