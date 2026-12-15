import { useEffect, useState } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { Activity } from 'lucide-react';
import { getHealth } from '../api/systemApi.js';
import Badge from '../components/ui/Badge.jsx';
import Button from '../components/ui/Button.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import FormField from '../components/ui/FormField.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { validateLoginForm } from '../utils/validators.js';

export default function LoginPage() {
  const { isAuthenticated, login, authNotice } = useAuth();
  const location = useLocation();
  const [values, setValues] = useState({ email: '', password: '' });
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [healthStatus, setHealthStatus] = useState('checking');

  useEffect(() => {
    let active = true;
    getHealth()
      .then((res) => {
        if (active) setHealthStatus(res?.status === 'ok' ? 'online' : 'offline');
      })
      .catch(() => {
        if (active) setHealthStatus('offline');
      });
    return () => {
      active = false;
    };
  }, []);

  if (isAuthenticated) {
    const target = location.state?.from || '/dashboard';
    return <Navigate to={target} replace />;
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    const validationErrors = validateLoginForm(values);
    if (Object.keys(validationErrors).length > 0) {
      setErrors(validationErrors);
      return;
    }

    setErrors({});
    setSubmitError(null);
    setSubmitting(true);
    try {
      await login({ email: values.email.trim(), password: values.password });
    } catch (err) {
      setSubmitError(err);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="row-wrap" style={{ justifyContent: 'space-between', marginBottom: 'var(--space-4)' }}>
          <div className="row-wrap" style={{ gap: '8px', fontWeight: 700, fontSize: '1.2rem' }}>
            <Activity size={22} color="var(--color-primary)" />
            <span>TeamPulse</span>
          </div>
          <Badge variant={healthStatus === 'online' ? 'success' : 'neutral'}>
            Backend {healthStatus === 'online' ? 'Online' : healthStatus === 'checking' ? 'Checking' : 'Offline'}
          </Badge>
        </div>

        <h1 style={{ fontSize: '1.35rem', marginBottom: 'var(--space-1)' }}>Sign in to TeamPulse</h1>
        <p style={{ color: 'var(--color-text-muted)', fontSize: '0.9rem', marginBottom: 'var(--space-5)' }}>
          Cricket Team Management &amp; AI Performance Analytics
        </p>

        {authNotice && !submitError && (
          <div style={{ marginBottom: 'var(--space-4)' }}>
            <ErrorBanner error={authNotice} pendingPhase="Phase 3" pendingFeature="Cookie-based authentication" />
          </div>
        )}

        {submitError && (
          <div style={{ marginBottom: 'var(--space-4)' }}>
            <ErrorBanner error={submitError} pendingPhase="Phase 3" pendingFeature="Authentication login" />
          </div>
        )}

        <form onSubmit={handleSubmit} noValidate>
          <FormField label="Email" htmlFor="login-email" error={errors.email}>
            <input
              id="login-email"
              type="email"
              className="form-input"
              autoComplete="email"
              value={values.email}
              onChange={(e) => setValues((prev) => ({ ...prev, email: e.target.value }))}
              required
            />
          </FormField>

          <FormField label="Password" htmlFor="login-password" error={errors.password}>
            <input
              id="login-password"
              type="password"
              className="form-input"
              autoComplete="current-password"
              value={values.password}
              onChange={(e) => setValues((prev) => ({ ...prev, password: e.target.value }))}
              required
            />
          </FormField>

          <Button type="submit" style={{ width: '100%' }} disabled={submitting}>
            {submitting ? 'Signing in...' : 'Sign In'}
          </Button>
        </form>

        <p style={{ marginTop: 'var(--space-4)', marginBottom: 0, textAlign: 'center', fontSize: '0.875rem' }}>
          Need an account? <Link to="/register">Register here</Link>
        </p>
      </div>
    </div>
  );
}
