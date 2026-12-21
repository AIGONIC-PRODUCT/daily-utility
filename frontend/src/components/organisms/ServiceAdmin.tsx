import { useEffect, useState, type FormEvent } from 'react';
import { toast } from 'sonner';
import { Button, Input, Surface } from '../ui/primitives';
import { api } from '../../services/api';

interface ManagedService {
  id: number;
  name: string;
  category: string;
  worker_category: string;
  description: string;
  base_price: number;
  is_free: boolean;
  duration: string;
  active: boolean;
}

type ServiceForm = Omit<ManagedService, 'id' | 'active'>;

const emptyService: ServiceForm = {
  name: '',
  category: '',
  worker_category: '',
  description: '',
  base_price: 0,
  is_free: false,
  duration: '1 hour',
};

export function ServiceAdmin() {
  const [services, setServices] = useState<ManagedService[]>([]);
  const [form, setForm] = useState<ServiceForm>(emptyService);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const refresh = async () => {
    const data = await api<ManagedService[]>('/agency/services');
    setServices(data);
  };

  useEffect(() => {
    refresh().catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Could not load services.'));
  }, []);

  const reset = () => {
    setForm(emptyService);
    setEditingId(null);
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      await api(editingId ? `/agency/services/${editingId}` : '/agency/services', {
        method: editingId ? 'PATCH' : 'POST',
        body: form,
      });
      await refresh();
      reset();
      toast.success(editingId ? 'Service updated.' : 'Service created.');
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not save this service.';
      setError(message);
      toast.error(message);
    } finally {
      setBusy(false);
    }
  };

  const toggleActive = async (service: ManagedService) => {
    setError('');
    try {
      if (service.active) {
        await api(`/agency/services/${service.id}`, { method: 'DELETE' });
      } else {
        await api(`/agency/services/${service.id}`, { method: 'PATCH', body: { active: true } });
      }
      await refresh();
      toast.success(service.active ? 'Service deactivated.' : 'Service reactivated.');
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not update this service.';
      setError(message);
      toast.error(message);
    }
  };

  return <div className="screen-stack">
    <header className="page-title"><span className="eyebrow">AGENCY TOOLS</span><h1>Service management</h1><p>Create, update, and deactivate services without removing booking history.</p></header>
    <Surface>
      <form className="service-admin-form" onSubmit={save}>
        <h2>{editingId ? 'Edit service' : 'Add a service'}</h2>
        <Input label="Service name" required minLength={2} maxLength={160} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} />
        <Input label="Customer category" required value={form.category} onChange={(event) => setForm({ ...form, category: event.target.value })} />
        <Input label="Worker category" required value={form.worker_category} onChange={(event) => setForm({ ...form, worker_category: event.target.value })} />
        <Input label="Description" value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} />
        <Input label="Starting price (INR)" type="number" min="0" step="0.01" required value={form.base_price} onChange={(event) => setForm({ ...form, base_price: Number(event.target.value) })} />
        <label className="service-free-toggle"><input type="checkbox" checked={form.is_free} onChange={(event) => setForm({ ...form, is_free: event.target.checked, base_price: event.target.checked ? 0 : form.base_price })} /><span><b>Offer this service for free</b><small>Free services are shown as ₹0 and do not open online payment checkout.</small></span></label>
        <Input label="Estimated duration" required value={form.duration} onChange={(event) => setForm({ ...form, duration: event.target.value })} />
        {error && <p role="alert" className="form-error">{error}</p>}
        <div className="service-admin-actions"><Button type="submit" disabled={busy}>{busy ? 'Saving…' : editingId ? 'Save changes' : 'Create service'}</Button>{editingId && <Button kind="secondary" type="button" onClick={reset}>Cancel edit</Button>}</div>
      </form>
    </Surface>
    {services.map((service) => <Surface className="service-admin-row" key={service.id}>
      <div><h2>{service.name}</h2><p>{service.category} · {service.worker_category} · {service.is_free ? 'Free' : `₹${service.base_price.toLocaleString('en-IN')}`}</p><small>{service.active ? 'Visible in the customer catalogue' : 'Inactive; existing booking history is preserved'}</small></div>
      <div className="service-admin-actions">
        <Button kind="secondary" onClick={() => { setEditingId(service.id); setForm({ name: service.name, category: service.category, worker_category: service.worker_category, description: service.description, base_price: service.base_price, is_free: service.is_free, duration: service.duration }); }}>Edit</Button>
        <Button kind="secondary" onClick={() => void toggleActive(service)}>{service.active ? 'Deactivate' : 'Reactivate'}</Button>
      </div>
    </Surface>)}
  </div>;
}
