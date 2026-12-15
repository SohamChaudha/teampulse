import { useState } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { Activity } from 'lucide-react';
import Button from '../components/ui/Button.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import FormField from '../components/ui/FormField.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { validateRegisterForm } from '../utils/validators.js';

export default function RegisterPage() {
  const { isAuthenticated, register } = useAuth();
  const [values, setValues] = useState({
    full_name: '',
    email: '',
    password: '',
    confirmPassword: '',
  });
  const [errors, setErrors] = useState({});
  const [submitError, setSubmitError] = useState(null);
  const [registered, setRegistered] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    const validationErrors = validateRegisterForm(values);
    if (Object.keys(validationErrors).length > 0) {
      setErrors(validationErrors);
      return;
    }

    setErrors({});
    setSubmitError(null);
    setSubmitting(true);
    try {
      await register({
        full_name: values.full_name.trim(),
        email: values.email.trim(),
        password: values.password,
      });
      setRegistered(true);
    } catch (err) {
      setSubmitError(err);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="row-wrap" style={{ gap: '8px', fontWeight: 700, fontSize: '1.2rem', marginBottom: 'var(--space-4)' }}>
          <Activity size={22} color="var(--color-primary)" />
          <span>TeamPulse</span>
        </div>

        <h1 style={{ fontSize: '1.35rem', marginBottom: 'var(--space-1)' }}>Create Account</h1>
        <p style={{ color: 'var(--color-text-muted)', fontSize: '0.85rem', marginBottom: 'var(--space-4)' }}>
          New registrations default to the Player role. Club Admins assign elevated Manager or Coach access.
        </p>

        {registered ? (
          <div className="stack">
            <div className="alert alert-success" role="status">
              Account created successfully. You can now sign in.
            </div>
            <Link to="/login" className="btn btn-primary" style={{ width: '100%' }}>
              Go to Sign In
            </Link>
          </div>
        ) : (
          <>
            {submitError && (
              <div style={{ marginBottom: 'var(--space-4)' }}>
                <ErrorBanner error={submitError} pendingPhase="Phase 3" pendingFeature="User registration" />
              </div>
            )}

            <form onSubmit={handleSubmit} noValidate>
              <FormField label="Full Name" htmlFor="register-name" error={errors.full_name}>
                <input
                  id="register-name"
                  className="form-input"
                  value={values.full_name}
                  onChange={(e) => setValues((prev) => ({ ...prev, full_name: e.target.value }))}
                  required
                />
              </FormField>

              <FormField label="Email" htmlFor="register-email" error={errors.email}>
                <input
                  id="register-email"
                  type="email"
                  className="form-input"
                  value={values.email}
                  onChange={(e) => setValues((prev) => ({ ...prev, email: e.target.value }))}
                  required
                />
              </FormField>

              <FormField label="Password" htmlFor="register-password" error={errors.password}>
                <input
                  id="register-password"
                  type="password"
                  className="form-input"
                  value={values.password}
                  onChange={(e) => setValues((prev) => ({ ...prev, password: e.target.value }))}
                  required
                />
              </FormField>

              <FormField label="Confirm Password" htmlFor="register-confirm" error={errors.confirmPassword}>
                <input
                  id="register-confirm"
                  type="password"
                  className="form-input"
                  value={values.confirmPassword}
                  onChange={(e) => setValues((prev) => ({ ...prev, confirmPassword: e.target.value }))}
                  required
                />
              </FormField>

              <Button type="submit" style={{ width: '100%' }} disabled={submitting}>
                {submitting ? 'Creating Account...' : 'Register'}
              </Button>
            </form>
          </>
        )}

        <p style={{ marginTop: 'var(--space-4)', marginBottom: 0, textAlign: 'center', fontSize: '0.875rem' }}>
          Already have an account? <Link to="/login">Sign in</Link>
        </p>
      </div>
    </div>
  );
}
