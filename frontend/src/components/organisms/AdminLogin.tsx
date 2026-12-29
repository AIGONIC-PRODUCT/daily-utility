import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, ArrowRight, ShieldCheck } from 'lucide-react';
import { api, setAccessToken } from '../../services/api';
import { useAuthStore } from '../../features/auth/auth-store';
import type { User } from '../../features/types';
import { adminLoginSchema, zodFieldErrors } from '../../features/validation/schemas';
import { Button, Input } from '../ui/primitives';
import { ThemeToggle } from '../ui/ThemeToggle';
import { LanguageToggle } from '../ui/LanguageToggle';
import { tx } from '../../i18n';

export function AdminLogin() {
  useTranslation();
  const navigate = useNavigate();
  const setUser = useAuthStore((state) => state.setUser);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const lockRef = useRef(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || lockRef.current) return;
    const parsed = adminLoginSchema.safeParse({ email, password });
    if (!parsed.success) {
      setFieldErrors(zodFieldErrors(parsed.error));
      return;
    }
    lockRef.current = true;
    setBusy(true);
    setError('');
    setFieldErrors({});
    try {
      const result = await api<{ access_token: string; user: User }>('/auth/admin/login', {
        method: 'POST',
        body: { email_or_id: parsed.data.email, password: parsed.data.password },
      });
      if (result.user.role !== 'agency') {
        throw new Error('Use an agency administrator account to sign in here.');
      }
      if (!result.access_token) {
        throw new Error('Authentication token was missing from login response.');
      }
      setAccessToken(result.access_token);
      setUser(result.user);
      navigate('/', { replace: true });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not sign in to Daily Utility Admin.');
    } finally {
      lockRef.current = false;
      setBusy(false);
    }
  };

  return <main className="admin-login">
    <div className="auth-floating-controls"><LanguageToggle /><ThemeToggle /></div>
    <button className="back-link" type="button" onClick={() => navigate('/login')}><ArrowLeft size={17}/> {tx('User sign in')}</button>
    <form className="admin-login-card" noValidate onSubmit={submit}>
      <span className="admin-login-mark"><ShieldCheck size={23}/></span>
      <span className="eyebrow">{tx('DAILY UTILITY ADMIN')}</span>
      <h1>{tx('Administrator sign in')}</h1>
      <p>{tx('Use your private agency credentials to manage services, accounts, and bookings.')}</p>
      <Input label={tx('Administrator email')} type="email" autoComplete="username" required value={email} aria-invalid={Boolean(fieldErrors.email)} onChange={(event) => { setEmail(event.target.value); if (fieldErrors.email) setFieldErrors((f) => ({ ...f, email: '' })); if (error) setError(''); }} />
      {fieldErrors.email && <p role="alert" className="form-error field-inline-error">{tx(fieldErrors.email)}</p>}
      <Input label={tx('Password')} type="password" autoComplete="current-password" required value={password} aria-invalid={Boolean(fieldErrors.password)} onChange={(event) => { setPassword(event.target.value); if (fieldErrors.password) setFieldErrors((f) => ({ ...f, password: '' })); if (error) setError(''); }} />
      {fieldErrors.password && <p role="alert" className="form-error field-inline-error">{tx(fieldErrors.password)}</p>}
      {error && <p role="alert" className="form-error">{error}</p>}
      <Button type="submit" disabled={busy}>{busy ? tx('Signing in…') : tx('Sign in to admin')} <ArrowRight size={17}/></Button>
    </form>
  </main>;
}
