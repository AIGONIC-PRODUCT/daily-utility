import { useEffect, useState, type FormEvent } from 'react';
import { toast } from 'sonner';
import type { User } from '../../features/types';
import { api } from '../../services/api';
import { Button, Input, Status, Surface } from '../ui/primitives';

type ManagedUser = User & {
  created_at: string;
  is_active: boolean;
  is_verified: boolean;
};

type AuditEntry = {
  id: string;
  action: string;
  reason: string;
  created_at: string;
  admin: string;
  target: string;
};

export function AdminUserManagement({ user }: { user?: User | null }) {
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditEntry[]>([]);
  const [query, setQuery] = useState('');
  const [targetId, setTargetId] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const refresh = async () => {
    const [userRows, auditRows] = await Promise.all([
      api<ManagedUser[]>('/agency/users'),
      api<AuditEntry[]>('/agency/audit-logs'),
    ]);
    setUsers(userRows);
    setAuditLogs(auditRows);
  };

  useEffect(() => {
    refresh()
      .catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Could not load agency accounts.'))
      .finally(() => setLoading(false));
  }, []);

  const updateStatus = async (event: FormEvent) => {
    event.preventDefault();
    const target = users.find((item) => item.id === targetId);
    if (!target) return;
    setBusy(true);
    setError('');
    try {
      await api(`/agency/users/${encodeURIComponent(target.id)}/status`, {
        method: 'PATCH',
        body: { is_active: !target.is_active, reason: reason.trim() },
      });
      setTargetId('');
      setReason('');
      await refresh();
      toast.success(`${target.name}'s account ${target.is_active ? 'deactivated' : 'reactivated'}.`);
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not update this account.';
      setError(message);
      toast.error(message);
    } finally {
      setBusy(false);
    }
  };

  const visibleUsers = users.filter((item) =>
    `${item.name} ${item.email || ''} ${item.mobile || ''} ${item.role}`.toLowerCase().includes(query.toLowerCase()),
  );

  return <div className="screen-stack">
    <PageTitle />
    <label className="search-wrap catalog-search">
      <span className="sr-only">Search accounts</span>
      <input aria-label="Search accounts" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search name, email or mobile" />
    </label>
    {error && <p role="alert" className="form-error">{error}</p>}
    {loading ? <p role="status">Loading agency accounts…</p> : visibleUsers.length ? <div className="worker-review-list">
      {visibleUsers.map((item) => <Surface className="worker-review" key={item.id}>
        <span className="avatar">{item.name.split(' ').map((part) => part[0]).slice(0, 2).join('').toUpperCase()}</span>
        <div>
          <b>{item.name}</b>
          <small>{item.email || 'No email'} · {item.mobile || 'No mobile'} · {item.role}</small>
          <small>{item.is_verified ? 'Verified account' : 'Mobile not verified'} · Joined {new Date(item.created_at).toLocaleDateString()}</small>
        </div>
        <Status value={item.is_active ? 'Active' : 'Inactive'} />
        <Button
          kind="secondary"
          disabled={busy || item.id === user?.id}
          onClick={() => { setTargetId(item.id); setReason(''); setError(''); }}
        >{item.is_active ? 'Deactivate' : 'Reactivate'}</Button>
        {item.id === user?.id && <small>Current agency account</small>}
        {targetId === item.id && <form className="service-admin-form" onSubmit={updateStatus}>
          <Input label={`Reason for ${item.is_active ? 'deactivation' : 'reactivation'}`} required minLength={3} maxLength={1000} value={reason} onChange={(event) => setReason(event.target.value)} />
          <div className="service-admin-actions">
            <Button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Confirm status change'}</Button>
            <Button kind="secondary" type="button" disabled={busy} onClick={() => setTargetId('')}>Cancel</Button>
          </div>
        </form>}
      </Surface>)}
    </div> : <p>No accounts match your search.</p>}
    <section className="worker-review-list" aria-labelledby="agency-audit-title">
      <header className="section-header"><div><span className="eyebrow">ACCOUNTABILITY</span><h2 id="agency-audit-title">Recent account changes</h2></div></header>
      {auditLogs.length ? auditLogs.map((entry) => <Surface className="notification-card" key={entry.id}>
        <span className="notification-icon"><Status value={entry.action === 'account_activated' ? 'Active' : 'Inactive'} /></span>
        <span><b>{entry.admin} {entry.action.replaceAll('_', ' ')}</b><small>{entry.target} · {entry.reason} · {new Date(entry.created_at).toLocaleString()}</small></span>
      </Surface>) : <p>No account changes recorded yet.</p>}
    </section>
  </div>;
}

function PageTitle() {
  return <header className="page-title">
    <span className="eyebrow">AGENCY TOOLS</span>
    <h1>Account management</h1>
    <p>Review accounts, safely deactivate/reactivate access, and inspect recent changes.</p>
  </header>;
}
