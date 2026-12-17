import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, ArrowRight, ShieldCheck } from 'lucide-react';
import { api, setAccessToken } from '../../services/api';
import { useAuthStore } from '../../features/auth/auth-store';
import type { User } from '../../features/types';
import { Button, Input } from '../ui/primitives';

export function AdminLogin() {
  const navigate = useNavigate();
  const setUser = useAuthStore((state) => state.setUser);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const result = await api<{ access_token: string; user: User }>('/auth/admin/login', {
        method: 'POST',
        body: { email_or_id: email, password },
      });
      if (result.user.role !== 'agency') {
        throw new Error('Use an agency administrator account to sign in here.');
      }
      setAccessToken(result.access_token);
      setUser(result.user);
      navigate('/');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not sign in to Daily Utility Admin.');
    } finally {
      setBusy(false);
    }
  };

  return <main className="admin-login">
    <button className="back-link" type="button" onClick={() => navigate('/login')}><ArrowLeft size={17}/> User sign in</button>
    <form className="admin-login-card" onSubmit={submit}>
      <span className="admin-login-mark"><ShieldCheck size={23}/></span>
      <span className="eyebrow">DAILY UTILITY ADMIN</span>
      <h1>Administrator sign in</h1>
      <p>Use your private agency credentials to manage services, accounts, and bookings.</p>
      <Input label="Administrator email" type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} />
      <Input label="Password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
      {error && <p role="alert" className="form-error">{error}</p>}
      <Button type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in to admin'} <ArrowRight size={17}/></Button>
    </form>
  </main>;
}
