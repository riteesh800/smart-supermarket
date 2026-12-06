import React, { useState, useEffect, useRef } from 'react';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

function getPasswordStrength(password) {
  if (!password) return { score: 0, label: '', color: 'transparent' };
  let score = 0;
  if (password.length >= 6) score += 1;
  if (password.length >= 10) score += 1;
  if (/[A-Z]/.test(password) && /[a-z]/.test(password)) score += 1;
  if (/\d/.test(password) || /[^a-zA-Z0-9]/.test(password)) score += 1;

  if (score <= 1) return { score: 1, label: 'Weak', color: '#ef4444' };
  if (score === 2) return { score: 2, label: 'Fair', color: '#f59e0b' };
  if (score === 3) return { score: 3, label: 'Good', color: '#3b82f6' };
  return { score: 4, label: 'Strong', color: '#10b981' };
}

function PasswordToggleIcon({ open }) {
  if (open) {
    return (
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
        <circle cx="12" cy="12" r="3" />
      </svg>
    );
  }
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
      <line x1="1" y1="1" x2="23" y2="23" />
    </svg>
  );
}

function GoogleLogoIcon() {
  return (
    <svg className="google-icon" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
      />
      <path
        fill="#34A853"
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
      />
      <path
        fill="#FBBC05"
        d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
      />
      <path
        fill="#EA4335"
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
      />
    </svg>
  );
}

export default function AuthModal({ isOpen, onClose, initialTab = 'login', onSuccess }) {
  const {
    user,
    login,
    register,
    oauthNotice,
    linkAccount,
    updateProfile,
    changePassword,
    forgotPassword,
    resetPassword,
    logoutAll,
    clearOauthNotice,
  } = useAuth();

  const [tab, setTab] = useState(initialTab); // 'login' | 'register' | 'link_account' | 'config_info' | 'forgot_password' | 'reset_password' | 'account'
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [isRedirecting, setIsRedirecting] = useState(false);
  const [redirectStage, setRedirectStage] = useState('connecting'); // 'connecting' | 'waking'
  const [error, setError] = useState(null);
  const [successMsg, setSuccessMsg] = useState(null);
  const [configRedirectUri, setConfigRedirectUri] = useState('');

  // Account linking state
  const [linkPassword, setLinkPassword] = useState('');
  const [showLinkPassword, setShowLinkPassword] = useState(false);

  // Forgot / Reset password state
  const [resetTokenInput, setResetTokenInput] = useState('');
  const [resetNewPassword, setResetNewPassword] = useState('');
  const [resetConfirmPassword, setResetConfirmPassword] = useState('');

  // Account settings state
  const [profileName, setProfileName] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newAccountPassword, setNewAccountPassword] = useState('');
  const [confirmAccountPassword, setConfirmAccountPassword] = useState('');
  const [showAccountPasswords, setShowAccountPasswords] = useState(false);

  const wakingTimerRef = useRef(null);

  const clearWakingTimer = () => {
    if (wakingTimerRef.current) {
      clearTimeout(wakingTimerRef.current);
      wakingTimerRef.current = null;
    }
  };

  // Reset redirecting flag if browser restores page via back/forward cache (bfcache)
  useEffect(() => {
    const handlePageShow = () => {
      clearWakingTimer();
      setIsRedirecting(false);
      setRedirectStage('connecting');
      setLoading(false);
    };
    window.addEventListener('pageshow', handlePageShow);
    return () => {
      window.removeEventListener('pageshow', handlePageShow);
      clearWakingTimer();
    };
  }, []);

  // Sync state when modal opens or oauthNotice arrives
  useEffect(() => {
    if (!isOpen) return;

    clearWakingTimer();
    setIsRedirecting(false);
    setRedirectStage('connecting');
    setLoading(false);
    setLinkPassword('');
    setSuccessMsg(null);

    if (oauthNotice) {
      if (oauthNotice.type === 'linking_required') {
        setTab('link_account');
        setError(null);
      } else if (oauthNotice.type === 'config_required') {
        setTab('config_info');
        setError(oauthNotice.message);
      } else if (oauthNotice.type === 'reset_password') {
        setTab('reset_password');
        setResetTokenInput(oauthNotice.token || '');
        setResetNewPassword('');
        setResetConfirmPassword('');
        setError(null);
      } else if (oauthNotice.type === 'error') {
        setTab(initialTab === 'register' ? 'register' : 'login');
        setError(oauthNotice.message);
      }
    } else {
      setTab(initialTab);
      setError(null);
      if (initialTab === 'account' && user) {
        setProfileName(user.name || '');
        setCurrentPassword('');
        setNewAccountPassword('');
        setConfirmAccountPassword('');
      } else {
        setPassword('');
        setConfirmPassword('');
      }
    }

    // Silently pre-warm backend & inspect redirect URI when auth modal opens
    if (initialTab === 'login' || initialTab === 'register') {
      api.getGoogleConfigStatus()
        .then((res) => {
          if (res?.redirect_uri) setConfigRedirectUri(res.redirect_uri);
        })
        .catch(() => {});
    }
  }, [isOpen, initialTab, oauthNotice, user]);

  if (!isOpen) return null;

  const switchAuthTab = (nextTab) => {
    if (clearOauthNotice) clearOauthNotice();
    setTab(nextTab);
    setError(null);
    setSuccessMsg(null);
    setPassword('');
    setConfirmPassword('');
  };

  const handleClose = () => {
    clearWakingTimer();
    setIsRedirecting(false);
    if (clearOauthNotice) clearOauthNotice();
    onClose();
  };

  // Email + Password Login / Sign Up
  const handlePasswordSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);
    setLoading(true);

    try {
      const cleanEmail = email.trim().toLowerCase();
      if (!cleanEmail || !EMAIL_PATTERN.test(cleanEmail)) {
        throw new Error('Please enter a valid email address.');
      }

      if (tab === 'register') {
        const cleanName = name.trim().replace(/\s+/g, ' ');
        if (cleanName.length < 2) {
          throw new Error('Please enter your full name (at least 2 characters).');
        }
        if (!password || !password.trim()) {
          throw new Error('Please choose a password.');
        }
        if (password.length < 6) {
          throw new Error('Password must be at least 6 characters long.');
        }
        if (password.length > 128) {
          throw new Error('Password must not exceed 128 characters.');
        }
        if (password.trim().toLowerCase() === cleanEmail) {
          throw new Error('Password cannot be the same as your email address.');
        }
        if (password !== confirmPassword) {
          throw new Error('Passwords do not match.');
        }
        await register(cleanName, cleanEmail, password, confirmPassword);
      } else {
        if (!password) {
          throw new Error('Please enter your password.');
        }
        await login(cleanEmail, password);
      }

      if (clearOauthNotice) clearOauthNotice();
      if (onSuccess) onSuccess();
      onClose();
    } catch (err) {
      setError(err.message || 'Authentication failed. Please check your credentials.');
    } finally {
      setLoading(false);
    }
  };

  // Real Google OAuth 2.0 flow initiation (single backend call -> direct Google redirect)
  const handleInitiateGoogleOAuth = async () => {
    if (isRedirecting || loading) return;
    setError(null);
    setSuccessMsg(null);
    setIsRedirecting(true);
    setRedirectStage('connecting');

    clearWakingTimer();
    wakingTimerRef.current = setTimeout(() => {
      setRedirectStage('waking');
    }, 3500);

    try {
      const res = await api.getGoogleAuthUrl('select_account', '/', window.location.origin);
      clearWakingTimer();

      if (res?.redirect_uri) {
        setConfigRedirectUri(res.redirect_uri);
      }

      if (res && res.configured === false) {
        setIsRedirecting(false);
        setRedirectStage('connecting');
        setTab('config_info');
        setError(res.message || 'Google OAuth credentials are not configured on the backend.');
        return;
      }

      if (res && res.auth_url) {
        window.location.assign(res.auth_url);
        return;
      }

      throw new Error('Server did not return a Google authorization URL.');
    } catch (err) {
      clearWakingTimer();
      setIsRedirecting(false);
      setRedirectStage('connecting');
      setError(err.message || 'Could not initiate Google Sign-In. Please try again.');
    }
  };

  // Explicit Account Linking Submission
  const handleAccountLinkSubmit = async (e) => {
    e.preventDefault();
    if (!oauthNotice || !oauthNotice.ticket) {
      setError('Linking session has expired. Please try signing in with Google again.');
      return;
    }
    if (!linkPassword) {
      setError('Please enter your SmartMart account password.');
      return;
    }

    setError(null);
    setLoading(true);
    try {
      await linkAccount(oauthNotice.ticket, linkPassword);
      if (clearOauthNotice) clearOauthNotice();
      if (onSuccess) onSuccess();
      onClose();
    } catch (err) {
      setError(err.message || 'Account linking failed. Please verify your password.');
    } finally {
      setLoading(false);
    }
  };

  const handleForgotPasswordSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);
    const cleanEmail = email.trim().toLowerCase();
    if (!cleanEmail || !EMAIL_PATTERN.test(cleanEmail)) {
      setError('Please enter a valid email address.');
      return;
    }

    setLoading(true);
    try {
      const res = await forgotPassword(cleanEmail);
      setSuccessMsg(res.message || 'Password reset instructions sent if an account exists.');
    } catch (err) {
      setError(err.message || 'Could not process password reset request.');
    } finally {
      setLoading(false);
    }
  };

  const handleResetPasswordSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);

    if (!resetTokenInput.trim()) {
      setError('Reset code is required.');
      return;
    }
    if (resetNewPassword.length < 6) {
      setError('New password must be at least 6 characters long.');
      return;
    }
    if (resetNewPassword !== resetConfirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      const res = await resetPassword(resetTokenInput.trim(), resetNewPassword);
      setSuccessMsg(res.message || 'Password reset successful. You can now sign in.');
      setResetNewPassword('');
      setResetConfirmPassword('');
      setResetTokenInput('');
      setTimeout(() => {
        if (clearOauthNotice) clearOauthNotice();
        setTab('login');
      }, 1500);
    } catch (err) {
      setError(err.message || 'Could not reset password.');
    } finally {
      setLoading(false);
    }
  };

  const handleProfileSave = async (e) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);
    const cleaned = profileName.trim().replace(/\s+/g, ' ');
    if (cleaned.length < 2) {
      setError('Display name must be at least 2 characters.');
      return;
    }
    setLoading(true);
    try {
      await updateProfile(cleaned);
      setSuccessMsg('Profile name updated.');
    } catch (err) {
      setError(err.message || 'Could not update profile.');
    } finally {
      setLoading(false);
    }
  };

  const handleAccountPasswordSave = async (e) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);
    if (user?.has_password && !currentPassword) {
      setError('Please enter your current password.');
      return;
    }
    if (newAccountPassword.length < 6) {
      setError('New password must be at least 6 characters long.');
      return;
    }
    if (newAccountPassword !== confirmAccountPassword) {
      setError('New passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      const res = await changePassword(user?.has_password ? currentPassword : null, newAccountPassword);
      setCurrentPassword('');
      setNewAccountPassword('');
      setConfirmAccountPassword('');
      setSuccessMsg(res.message || 'Password saved successfully.');
    } catch (err) {
      setError(err.message || 'Could not update password.');
    } finally {
      setLoading(false);
    }
  };

  const handleLogoutAllDevices = async () => {
    setError(null);
    setLoading(true);
    try {
      await logoutAll();
      if (onSuccess) onSuccess();
      onClose();
    } catch (err) {
      setError(err.message || 'Could not sign out from all devices.');
    } finally {
      setLoading(false);
    }
  };

  const passwordStrength = getPasswordStrength(password);
  const passwordsMatch = Boolean(confirmPassword) && password === confirmPassword;
  const passwordsMismatch = Boolean(confirmPassword) && password !== confirmPassword;
  const showGoogleHighlight = Boolean(error && error.toLowerCase().includes('google'));

  return (
    <div className="auth-overlay" onClick={handleClose}>
      <div className="auth-modal" onClick={(e) => e.stopPropagation()}>
        <button className="auth-close-btn" onClick={handleClose} aria-label="Close dialog">
          ✕
        </button>

        {/* ──────────── TAB: ACCOUNT SETTINGS (LOGGED IN) ──────────── */}
        {tab === 'account' && user && (
          <div className="auth-account-view">
            <div className="auth-header">
              <div className="auth-brand-badge">
                <span className="auth-logo-icon">⚙️</span>
                <span>Account Settings</span>
              </div>
              <h3>{user.name || 'Your Account'}</h3>
              <p>{user.email}</p>
              <div className="auth-provider-pill">
                {user.auth_provider === 'google' && !user.has_password
                  ? 'Google Sign-In'
                  : user.auth_provider === 'google' && user.has_password
                    ? 'Google + Email Password'
                    : 'Email & Password'}
              </div>
            </div>

            {error && <div className="auth-error-banner">{error}</div>}
            {successMsg && <div className="auth-success-banner">{successMsg}</div>}

            <form onSubmit={handleProfileSave} className="auth-form">
              <div className="auth-field">
                <label htmlFor="profile-name">Display Name</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">👤</span>
                  <input
                    id="profile-name"
                    type="text"
                    required
                    minLength={2}
                    maxLength={100}
                    value={profileName}
                    onChange={(e) => setProfileName(e.target.value)}
                  />
                </div>
              </div>
              <button type="submit" className="auth-submit-btn" disabled={loading}>
                {loading ? 'Saving...' : 'Update Profile'}
              </button>
            </form>

            <div className="auth-divider">
              <span>{user.has_password ? 'Change Password' : 'Set a Password (Optional)'}</span>
            </div>

            <form onSubmit={handleAccountPasswordSave} className="auth-form">
              {user.has_password && (
                <div className="auth-field">
                  <label htmlFor="acc-cur-pw">Current Password</label>
                  <div className="auth-input-wrapper">
                    <span className="auth-field-icon">🔒</span>
                    <input
                      id="acc-cur-pw"
                      type={showAccountPasswords ? 'text' : 'password'}
                      placeholder="Current password"
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                    />
                    <button
                      type="button"
                      className="auth-password-toggle"
                      onClick={() => setShowAccountPasswords((p) => !p)}
                      tabIndex="-1"
                      aria-label={showAccountPasswords ? 'Hide passwords' : 'Show passwords'}
                    >
                      <PasswordToggleIcon open={showAccountPasswords} />
                    </button>
                  </div>
                </div>
              )}

              <div className="auth-field">
                <label htmlFor="acc-new-pw">{user.has_password ? 'New Password' : 'Create Password'}</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">🔑</span>
                  <input
                    id="acc-new-pw"
                    type={showAccountPasswords ? 'text' : 'password'}
                    placeholder="Minimum 6 characters"
                    value={newAccountPassword}
                    onChange={(e) => setNewAccountPassword(e.target.value)}
                  />
                  {!user.has_password && (
                    <button
                      type="button"
                      className="auth-password-toggle"
                      onClick={() => setShowAccountPasswords((p) => !p)}
                      tabIndex="-1"
                      aria-label={showAccountPasswords ? 'Hide passwords' : 'Show passwords'}
                    >
                      <PasswordToggleIcon open={showAccountPasswords} />
                    </button>
                  )}
                </div>
              </div>

              <div className="auth-field">
                <label htmlFor="acc-conf-pw">Confirm Password</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">🔑</span>
                  <input
                    id="acc-conf-pw"
                    type={showAccountPasswords ? 'text' : 'password'}
                    placeholder="Re-enter password"
                    value={confirmAccountPassword}
                    onChange={(e) => setConfirmAccountPassword(e.target.value)}
                  />
                </div>
              </div>

              <button type="submit" className="auth-btn-secondary" disabled={loading}>
                {user.has_password ? 'Update Password' : 'Enable Email + Password Login'}
              </button>
            </form>

            <button
              type="button"
              className="auth-btn-danger"
              onClick={handleLogoutAllDevices}
              disabled={loading}
            >
              Sign out of all devices
            </button>
          </div>
        )}

        {/* ──────────── TAB: CONFIG REQUIRED GUIDANCE ──────────── */}
        {tab === 'config_info' && (
          <div className="auth-config-view">
            <div className="auth-header">
              <div className="auth-brand-badge">
                <span className="auth-logo-icon">⚠️</span>
                <span>Google OAuth Setup Required</span>
              </div>
              <h3>Configuration Needed</h3>
              <p>To enable real Google Sign-In and account chooser, configure your Google Cloud OAuth credentials in your backend environment.</p>
            </div>

            {error && <div className="auth-error-banner">{error}</div>}

            <div className="auth-config-card">
              <h4>Quick Setup Steps:</h4>
              <ol className="auth-config-list">
                <li>Open <strong>Google Cloud Console</strong> &rarr; <em>APIs &amp; Services</em> &rarr; <em>Credentials</em></li>
                <li>Create an <strong>OAuth 2.0 Client ID</strong> (Web application)</li>
                <li>Add to <strong>Authorized redirect URIs</strong>:
                  <code>{configRedirectUri || 'http://localhost:8000/api/auth/google/callback'}</code>
                </li>
                <li>Add credentials to your backend environment:
                  <pre>
{`GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-client-secret
GOOGLE_REDIRECT_URI=${configRedirectUri || 'http://localhost:8000/api/auth/google/callback'}`}
                  </pre>
                </li>
              </ol>
            </div>

            <div className="auth-subview-actions" style={{ marginTop: '18px', display: 'flex', gap: '10px' }}>
              <button
                type="button"
                className="auth-submit-btn"
                style={{ flex: 1 }}
                onClick={() => switchAuthTab('login')}
              >
                Sign in with Email instead
              </button>
            </div>
          </div>
        )}

        {/* ──────────── TAB: ACCOUNT LINKING REQUIRED (Case 3b) ──────────── */}
        {tab === 'link_account' && (
          <div className="auth-linking-view">
            <div className="auth-header">
              <div className="auth-brand-badge">
                <span className="auth-logo-icon">🔗</span>
                <span>Account Linking Required</span>
              </div>
              <h3>Link Google Account</h3>
              <p>
                An account with <strong>{oauthNotice?.email}</strong> is already registered with password authentication.
                To link your Google identity, please enter your existing SmartMart password.
              </p>
            </div>

            {error && <div className="auth-error-banner">{error}</div>}

            <form onSubmit={handleAccountLinkSubmit} className="auth-form">
              <div className="auth-field">
                <label>Registered Email</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">✉️</span>
                  <input
                    type="email"
                    disabled
                    value={oauthNotice?.email || ''}
                    style={{ opacity: 0.85, cursor: 'not-allowed' }}
                  />
                </div>
              </div>

              <div className="auth-field">
                <label htmlFor="link-password">Your SmartMart Password</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">🔒</span>
                  <input
                    id="link-password"
                    type={showLinkPassword ? 'text' : 'password'}
                    required
                    autoFocus
                    placeholder="Enter your existing account password"
                    value={linkPassword}
                    onChange={(e) => setLinkPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    className="auth-password-toggle"
                    onClick={() => setShowLinkPassword((p) => !p)}
                    tabIndex="-1"
                    aria-label={showLinkPassword ? 'Hide password' : 'Show password'}
                    title={showLinkPassword ? 'Hide password' : 'Show password'}
                  >
                    <PasswordToggleIcon open={showLinkPassword} />
                  </button>
                </div>
              </div>

              <button
                type="submit"
                className="auth-submit-btn"
                disabled={loading || !linkPassword}
              >
                {loading ? (
                  <span className="auth-btn-spinner">Linking Account...</span>
                ) : (
                  <span>Verify Password &amp; Link Google Account</span>
                )}
              </button>

              <button
                type="button"
                className="auth-btn-secondary"
                onClick={() => switchAuthTab('login')}
              >
                Cancel and Return to Sign In
              </button>
            </form>
          </div>
        )}

        {/* ──────────── TAB: FORGOT PASSWORD ──────────── */}
        {tab === 'forgot_password' && (
          <div className="auth-forgot-view">
            <div className="auth-header">
              <div className="auth-brand-badge">
                <span className="auth-logo-icon">🔐</span>
                <span>Password Recovery</span>
              </div>
              <h3>Reset Your Password</h3>
              <p>Enter your registered email address and we will send password reset instructions.</p>
            </div>

            {error && <div className="auth-error-banner">{error}</div>}
            {successMsg && <div className="auth-success-banner">{successMsg}</div>}

            <form onSubmit={handleForgotPasswordSubmit} className="auth-form">
              <div className="auth-field">
                <label htmlFor="forgot-email">Email Address</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">✉️</span>
                  <input
                    id="forgot-email"
                    type="email"
                    required
                    autoComplete="email"
                    placeholder="name@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>
              </div>

              <button type="submit" className="auth-submit-btn" disabled={loading}>
                {loading ? <span className="auth-btn-spinner">Sending...</span> : <span>Send Reset Link</span>}
              </button>

              <button
                type="button"
                className="auth-btn-secondary"
                onClick={() => {
                  setError(null);
                  setSuccessMsg(null);
                  setTab('reset_password');
                }}
              >
                Already have a reset code?
              </button>

              <button
                type="button"
                className="auth-btn-secondary"
                onClick={() => switchAuthTab('login')}
              >
                Back to Sign In
              </button>
            </form>
          </div>
        )}

        {/* ──────────── TAB: RESET PASSWORD ──────────── */}
        {tab === 'reset_password' && (
          <div className="auth-reset-view">
            <div className="auth-header">
              <div className="auth-brand-badge">
                <span className="auth-logo-icon">🔑</span>
                <span>Password Recovery</span>
              </div>
              <h3>Choose a New Password</h3>
              <p>Enter your reset code and choose a strong new password.</p>
            </div>

            {error && <div className="auth-error-banner">{error}</div>}
            {successMsg && <div className="auth-success-banner">{successMsg}</div>}

            <form onSubmit={handleResetPasswordSubmit} className="auth-form">
              <div className="auth-field">
                <label htmlFor="reset-token">Reset Code</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">🎫</span>
                  <input
                    id="reset-token"
                    type="text"
                    required
                    placeholder="Paste reset token"
                    value={resetTokenInput}
                    onChange={(e) => setResetTokenInput(e.target.value)}
                  />
                </div>
              </div>

              <div className="auth-field">
                <label htmlFor="reset-new-pw">New Password</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">🔒</span>
                  <input
                    id="reset-new-pw"
                    type={showPassword ? 'text' : 'password'}
                    required
                    minLength={6}
                    placeholder="Minimum 6 characters"
                    value={resetNewPassword}
                    onChange={(e) => setResetNewPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    className="auth-password-toggle"
                    onClick={() => setShowPassword((p) => !p)}
                    tabIndex="-1"
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                  >
                    <PasswordToggleIcon open={showPassword} />
                  </button>
                </div>
              </div>

              <div className="auth-field">
                <label htmlFor="reset-conf-pw">Confirm New Password</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">🔑</span>
                  <input
                    id="reset-conf-pw"
                    type={showPassword ? 'text' : 'password'}
                    required
                    placeholder="Re-enter new password"
                    value={resetConfirmPassword}
                    onChange={(e) => setResetConfirmPassword(e.target.value)}
                  />
                </div>
              </div>

              <button type="submit" className="auth-submit-btn" disabled={loading}>
                {loading ? <span className="auth-btn-spinner">Resetting...</span> : <span>Reset Password</span>}
              </button>

              <button
                type="button"
                className="auth-btn-secondary"
                onClick={() => switchAuthTab('login')}
              >
                Back to Sign In
              </button>
            </form>
          </div>
        )}

        {/* ──────────── TAB: LOGIN & REGISTER ──────────── */}
        {(tab === 'login' || tab === 'register') && (
          <>
            <div className="auth-header">
              <div className="auth-brand-badge">
                <span className="auth-logo-icon">🏪</span>
                <span>SmartMart AI Intelligence</span>
              </div>
              <h3>{tab === 'login' ? 'Welcome Back' : 'Create an Account'}</h3>
              <p>
                {tab === 'login'
                  ? 'Sign in to access your saved supermarket data and AI models'
                  : 'Create your isolated workspace for inventory, forecasting & AI analytics'}
              </p>
            </div>

            <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'login'}
                className={`auth-tab ${tab === 'login' ? 'active' : ''}`}
                onClick={() => switchAuthTab('login')}
                disabled={loading || isRedirecting}
              >
                Sign In
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'register'}
                className={`auth-tab ${tab === 'register' ? 'active' : ''}`}
                onClick={() => switchAuthTab('register')}
                disabled={loading || isRedirecting}
              >
                Create Account
              </button>
            </div>

            {error && (
              <div className="auth-error-banner">
                <span>{error}</span>
                {tab === 'register' && error.toLowerCase().includes('already exists') && !showGoogleHighlight && (
                  <button
                    type="button"
                    className="auth-inline-link"
                    style={{ marginLeft: 8 }}
                    onClick={() => switchAuthTab('login')}
                  >
                    Sign in instead &rarr;
                  </button>
                )}
              </div>
            )}

            {/* Google OAuth Section */}
            <div className="auth-social-section">
              <button
                type="button"
                className={`google-auth-btn ${showGoogleHighlight ? 'highlighted' : ''}`}
                onClick={handleInitiateGoogleOAuth}
                disabled={loading || isRedirecting}
              >
                {isRedirecting ? (
                  <span className="auth-btn-spinner">
                    {redirectStage === 'waking'
                      ? 'Waking server & connecting to Google...'
                      : 'Connecting to Google...'}
                  </span>
                ) : (
                  <>
                    <GoogleLogoIcon />
                    <span>{tab === 'login' ? 'Continue with Google' : 'Sign up with Google'}</span>
                  </>
                )}
              </button>
            </div>

            {/* Divider */}
            <div className="auth-divider">
              <span>or continue with email</span>
            </div>

            {/* Email + Password Form */}
            <form onSubmit={handlePasswordSubmit} className="auth-form" noValidate>
              {tab === 'register' && (
                <div className="auth-field">
                  <label htmlFor="auth-name">Full Name</label>
                  <div className="auth-input-wrapper">
                    <span className="auth-field-icon">👤</span>
                    <input
                      id="auth-name"
                      type="text"
                      required
                      autoComplete="name"
                      placeholder="e.g. Alex Morgan"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </div>
                </div>
              )}

              <div className="auth-field">
                <label htmlFor="auth-email">Email Address</label>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">✉️</span>
                  <input
                    id="auth-email"
                    type="email"
                    required
                    autoComplete="email"
                    placeholder="name@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>
              </div>

              <div className="auth-field">
                <div className="auth-row-between">
                  <label htmlFor="auth-password">Password</label>
                  {tab === 'login' && (
                    <button
                      type="button"
                      className="auth-forgot-link"
                      onClick={() => {
                        setError(null);
                        setSuccessMsg(null);
                        setTab('forgot_password');
                      }}
                    >
                      Forgot password?
                    </button>
                  )}
                </div>
                <div className="auth-input-wrapper">
                  <span className="auth-field-icon">🔒</span>
                  <input
                    id="auth-password"
                    type={showPassword ? 'text' : 'password'}
                    required
                    autoComplete={tab === 'register' ? 'new-password' : 'current-password'}
                    placeholder={tab === 'register' ? 'Choose a password (min 6 chars)' : 'Enter your password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    className="auth-password-toggle"
                    onClick={() => setShowPassword((p) => !p)}
                    tabIndex="-1"
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                    title={showPassword ? 'Hide password' : 'Show password'}
                  >
                    <PasswordToggleIcon open={showPassword} />
                  </button>
                </div>

                {tab === 'register' && password && (
                  <div className="auth-password-strength">
                    <div className="strength-bars">
                      {[1, 2, 3, 4].map((level) => (
                        <span
                          key={level}
                          className="strength-bar"
                          style={{
                            background: passwordStrength.score >= level ? passwordStrength.color : 'rgba(255,255,255,0.12)',
                          }}
                        />
                      ))}
                    </div>
                    <span className="strength-label" style={{ color: passwordStrength.color }}>
                      {passwordStrength.label}
                    </span>
                  </div>
                )}
              </div>

              {tab === 'register' && (
                <div className="auth-field">
                  <label htmlFor="auth-confirm-password">Confirm Password</label>
                  <div className="auth-input-wrapper">
                    <span className="auth-field-icon">🔑</span>
                    <input
                      id="auth-confirm-password"
                      type={showConfirmPassword ? 'text' : 'password'}
                      required
                      autoComplete="new-password"
                      placeholder="Re-enter your password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                    />
                    <button
                      type="button"
                      className="auth-password-toggle"
                      onClick={() => setShowConfirmPassword((p) => !p)}
                      tabIndex="-1"
                      aria-label={showConfirmPassword ? 'Hide password' : 'Show password'}
                      title={showConfirmPassword ? 'Hide password' : 'Show password'}
                    >
                      <PasswordToggleIcon open={showConfirmPassword} />
                    </button>
                  </div>
                  {passwordsMatch && (
                    <span className="auth-field-hint valid">✓ Passwords match</span>
                  )}
                  {passwordsMismatch && (
                    <span className="auth-field-hint invalid">Passwords do not match</span>
                  )}
                </div>
              )}

              <button
                type="submit"
                className="auth-submit-btn"
                disabled={loading || isRedirecting}
              >
                {loading ? (
                  <span className="auth-btn-spinner">
                    {tab === 'login' ? 'Signing In...' : 'Creating Account...'}
                  </span>
                ) : (
                  <span>{tab === 'login' ? 'Sign In to SmartMart' : 'Create Free Account'}</span>
                )}
              </button>
            </form>

            <div className="auth-footer-prompt">
              {tab === 'login' ? (
                <>
                  Don&apos;t have an account?{' '}
                  <button
                    type="button"
                    className="auth-inline-link"
                    onClick={() => switchAuthTab('register')}
                  >
                    Register here
                  </button>
                </>
              ) : (
                <>
                  Already registered?{' '}
                  <button
                    type="button"
                    className="auth-inline-link"
                    onClick={() => switchAuthTab('login')}
                  >
                    Sign in here
                  </button>
                </>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
