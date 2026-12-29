import { useEffect, useState, type FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Button, Input, Surface } from '../ui/primitives';
import { useAuthStore } from '../../features/auth/auth-store';
import type { Service, User } from '../../features/types';
import { api, getCurrentCoordinates } from '../../services/api';
import { profileSchema, zodFieldErrors } from '../../features/validation/schemas';

type ProfileDraft = {
  name: string;
  email: string;
  location: string;
  skills: string;
  availability: string;
  daily_pay: string;
  service_radius_km: string;
  working_hours: string;
  bio: string;
  categories: string[];
};

type WorkerPin = {
  latitude: number | null;
  longitude: number | null;
};

const draftFromUser = (user: User): ProfileDraft => ({
  name: user.name,
  email: user.email || '',
  location: user.worker_profile?.location || '',
  skills: user.worker_profile?.skills || '',
  availability: user.worker_profile?.availability || 'Available',
  daily_pay: String(user.worker_profile?.daily_pay || 0),
  service_radius_km: String(user.worker_profile?.service_radius_km || 15),
  working_hours: user.worker_profile?.working_hours || '08:00-20:00',
  bio: user.worker_profile?.bio || '',
  categories: user.worker_profile?.categories || (user.worker_profile?.category ? [user.worker_profile.category] : []),
});

export function ProfileEditor({ user }: { user: User | null | undefined }) {
  const setUser = useAuthStore((state) => state.setUser);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [workerPin, setWorkerPin] = useState<WorkerPin>({ latitude: null, longitude: null });
  const [pinSaved, setPinSaved] = useState(false);
  const [pinLoading, setPinLoading] = useState(false);
  const [pinSaving, setPinSaving] = useState(false);
  const [pinError, setPinError] = useState('');
  const servicesQuery = useQuery({ queryKey: ['services'], queryFn: () => api<Service[]>('/services') });
  const serviceCategories = [...new Set((servicesQuery.data || []).map((service) => service.worker_category).filter((value): value is string => Boolean(value)))];
  const [draft, setDraft] = useState<ProfileDraft>(() => user ? draftFromUser(user) : {
    name: '',
    email: '',
    location: '',
    skills: '',
    availability: 'Available',
    daily_pay: '0',
    service_radius_km: '15',
    working_hours: '08:00-20:00',
    bio: '',
    categories: [],
  });

  useEffect(() => {
    if (servicesQuery.error) {
      setError(servicesQuery.error instanceof Error ? servicesQuery.error.message : 'Could not load worker service categories.');
    }
  }, [servicesQuery.error]);

  useEffect(() => {
    let active = true;
    if (user) setDraft(draftFromUser(user));
    if (user?.role === 'worker') {
      setPinLoading(true);
      setPinError('');
      api<WorkerPin>('/profile/worker-location')
        .then((pin) => {
          if (active) {
            setWorkerPin(pin);
            setPinSaved(pin.latitude !== null && pin.longitude !== null);
          }
        })
        .catch((cause: unknown) => {
          if (active) setPinError(cause instanceof Error ? cause.message : 'Could not load your private GPS pin.');
        })
        .finally(() => { if (active) setPinLoading(false); });
    } else {
      setWorkerPin({ latitude: null, longitude: null });
      setPinSaved(false);
    }
    return () => { active = false; };
  }, [user]);

  const cancel = () => {
    if (user) setDraft(draftFromUser(user));
    setError('');
    setFieldErrors({});
    setEditing(false);
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!user || saving) return;
    const parsed = profileSchema.safeParse(draft);
    if (!parsed.success) {
      setFieldErrors(zodFieldErrors(parsed.error));
      setError('Please correct the highlighted fields.');
      return;
    }
    setFieldErrors({});
    setSaving(true);
    setError('');
    const body = {
      name: draft.name.trim(),
      email: draft.email.trim() || null,
      ...(user.role === 'worker' ? {
        location: draft.location.trim(),
        skills: draft.skills.trim(),
        availability: draft.availability.trim(),
        daily_pay: Number(draft.daily_pay),
        service_radius_km: Math.max(1, Math.min(100, Number(draft.service_radius_km) || 15)),
        working_hours: draft.working_hours.trim() || '08:00-20:00',
        bio: draft.bio.trim(),
        ...(draft.categories.length ? { categories: draft.categories } : {}),
      } : {}),
    };
    try {
      const updated = await api<User>('/profile', { method: 'PATCH', body });
      setUser(updated);
      setEditing(false);
      toast.success('Profile updated.');
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not update your profile.';
      setError(message);
      toast.error(message);
    } finally {
      setSaving(false);
    }
  };

  const useCurrentLocation = async () => {
    setPinError('');
    setPinSaving(true);
    try {
      const coords = await getCurrentCoordinates({ failed: 'Could not get your location. Enter coordinates manually or try again.' });
      setWorkerPin(coords);
      toast.success('GPS pin captured. Save it to your private worker profile location.');
    } catch (cause) {
      setPinError(cause instanceof Error ? cause.message : 'Could not get your location.');
    } finally {
      setPinSaving(false);
    }
  };

  const saveWorkerPin = async () => {
    setPinSaving(true);
    setPinError('');
    try {
      if (workerPin.latitude === null && workerPin.longitude === null) {
        if (pinSaved) {
          await api('/profile/worker-location', { method: 'DELETE' });
          toast.success('Private GPS pin removed.');
        }
        setPinSaved(false);
      } else if (workerPin.latitude === null || workerPin.longitude === null) {
        throw new Error('Enter both latitude and longitude, or clear both fields.');
      } else {
        await api<WorkerPin>('/profile/worker-location', { method: 'PUT', body: workerPin });
        setPinSaved(true);
        toast.success('Private GPS pin saved.');
      }
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not save your GPS pin.';
      setPinError(message);
      toast.error(message);
    } finally {
      setPinSaving(false);
    }
  };

  const updateWorkerCoordinate = (key: keyof WorkerPin, value: string) => {
    const parsed = value.trim() ? Number(value) : null;
    setWorkerPin((current) => ({ ...current, [key]: parsed !== null && Number.isFinite(parsed) ? parsed : null }));
  };

  return <Surface className="profile-editor">
    <div className="profile-card">
      <span className="avatar profile-avatar">{(user?.name || 'U').split(' ').map((part) => part[0]).slice(0, 2).join('').toUpperCase()}</span>
      <div>
        <h2>{user?.name || 'Your profile'}</h2>
        <p>{user?.email || 'Add an email address to your account'}</p>
        {user && <small className="profile-role">{user.role}</small>}
      </div>
      {!editing && <div className="profile-edit-actions">
        <Button kind="secondary" disabled={!user} onClick={() => setEditing(true)}>Edit profile</Button>
        {user?.role === 'customer' && <a className="button button-secondary" href="#profile-locations">Edit location (manual / GPS)</a>}
      </div>}
    </div>
    {editing && <form className="profile-editor-form" noValidate onSubmit={save}>
      <div className="profile-edit-grid">
        <div>
          <Input label="Full name" autoComplete="name" minLength={2} maxLength={160} required value={draft.name} aria-invalid={Boolean(fieldErrors.name)} onChange={(event) => { setDraft({ ...draft, name: event.target.value }); if (fieldErrors.name) setFieldErrors((f) => ({ ...f, name: '' })); }} />
          {fieldErrors.name && <p role="alert" className="form-error field-inline-error">{fieldErrors.name}</p>}
        </div>
        <div>
          <Input label="Email address" type="email" autoComplete="email" maxLength={254} value={draft.email} aria-invalid={Boolean(fieldErrors.email)} onChange={(event) => { setDraft({ ...draft, email: event.target.value }); if (fieldErrors.email) setFieldErrors((f) => ({ ...f, email: '' })); }} />
          {fieldErrors.email && <p role="alert" className="form-error field-inline-error">{fieldErrors.email}</p>}
        </div>
        <Input label="Mobile number" value={user?.mobile || 'Not added'} readOnly />
        {user?.role === 'worker' && <>
            <label className="field"><span>Primary service</span><select aria-label="Primary service" required={serviceCategories.length > 0 && draft.categories.length === 0} value={draft.categories[0] || ''} onChange={(event) => {
              const primary = event.target.value;
              setDraft((current) => ({ ...current, categories: [primary, ...current.categories.filter((category) => category !== primary)] }));
            }}><option value="">Select a service</option>{serviceCategories.map((category) => <option value={category} key={category}>{category}</option>)}</select></label>
          <Input label="Service area" maxLength={240} value={draft.location} onChange={(event) => setDraft({ ...draft, location: event.target.value })} />
          <Input label="Skills" maxLength={2000} value={draft.skills} onChange={(event) => setDraft({ ...draft, skills: event.target.value })} />
          <Input label="Daily pay (INR)" type="number" min="0" max="1000000" step="0.01" value={draft.daily_pay} onChange={(event) => setDraft({ ...draft, daily_pay: event.target.value })} />
          <Input label="Availability" maxLength={120} value={draft.availability} onChange={(event) => setDraft({ ...draft, availability: event.target.value })} />
          <Input label="Service radius (km)" type="number" min="1" max="100" value={draft.service_radius_km} onChange={(event) => setDraft({ ...draft, service_radius_km: event.target.value })} />
          <Input label="Working hours" maxLength={120} placeholder="08:00-20:00" value={draft.working_hours} onChange={(event) => setDraft({ ...draft, working_hours: event.target.value })} />
          <Input label="Bio & experience summary" maxLength={2000} value={draft.bio} onChange={(event) => setDraft({ ...draft, bio: event.target.value })} />
            <fieldset className="worker-category-options"><legend>Services you provide</legend>{serviceCategories.map((category) => <label key={category}><input type="checkbox" checked={draft.categories.includes(category)} onChange={(event) => setDraft((current) => {
              const categories = event.target.checked
                ? [...current.categories, category]
                : current.categories.filter((item) => item !== category);
              return { ...current, categories: categories.length ? categories : current.categories };
            })}/>{category}</label>)}</fieldset>
        </>}
      </div>
      {user?.role === 'worker' && <section className="profile-worker-location" aria-labelledby="worker-gps-title">
        <h3 id="worker-gps-title">Worker GPS pin (private)</h3>
        <p className="profile-editor-note">Your service area above is editable text. This optional GPS pin is stored privately and is not shown in public worker listings.</p>
        <div className="profile-edit-grid">
          <Input label="Worker latitude" type="number" min="-90" max="90" step="any" value={workerPin.latitude ?? ''} onChange={(event) => updateWorkerCoordinate('latitude', event.target.value)} />
          <Input label="Worker longitude" type="number" min="-180" max="180" step="any" value={workerPin.longitude ?? ''} onChange={(event) => updateWorkerCoordinate('longitude', event.target.value)} />
        </div>
        <div className="profile-edit-actions">
          <Button kind="secondary" type="button" disabled={pinLoading || pinSaving} onClick={useCurrentLocation}>{pinSaving ? 'Getting GPS location…' : 'Use current GPS location'}</Button>
          <Button type="button" disabled={pinLoading || pinSaving || (workerPin.latitude === null && workerPin.longitude === null && !pinSaved)} onClick={() => void saveWorkerPin()}>{pinSaving ? 'Saving GPS pin…' : workerPin.latitude === null && workerPin.longitude === null ? 'Remove GPS pin' : 'Save GPS pin'}</Button>
          {workerPin.latitude !== null && workerPin.longitude !== null && <a href={`https://www.openstreetmap.org/?mlat=${workerPin.latitude}&mlon=${workerPin.longitude}#map=16/${workerPin.latitude}/${workerPin.longitude}`} target="_blank" rel="noreferrer">View your pin on map</a>}
        </div>
        {pinLoading && <p role="status">Loading private GPS pin…</p>}
        {pinError && <p role="alert" className="form-error">{pinError}</p>}
      </section>}
      {user?.role !== 'worker' && <p className="profile-editor-note">Your mobile number is kept read-only here because changing it requires a verification step.</p>}
      {error && <p role="alert" className="form-error">{error}</p>}
      <div className="profile-edit-actions">
        <Button type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save profile'}</Button>
        <Button kind="secondary" type="button" disabled={saving} onClick={cancel}>Cancel</Button>
      </div>
    </form>}
  </Surface>;
}
