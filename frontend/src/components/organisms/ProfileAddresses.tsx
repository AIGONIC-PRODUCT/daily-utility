import { useEffect, useRef, useState, type FormEvent } from 'react';
import { MapPin } from 'lucide-react';
import { toast } from 'sonner';
import { api, getCurrentCoordinates, reverseGeocodeAddress } from '../../services/api';
import { savedAddressSchema, zodFieldErrors } from '../../features/validation/schemas';
import { Button, Input, Surface } from '../ui/primitives';

export interface SavedAddress {
  id: string;
  label: string;
  address: string;
  latitude: number | null;
  longitude: number | null;
}

type AddressDraft = {
  label: string;
  address: string;
  latitude: string;
  longitude: string;
};

const emptyDraft: AddressDraft = { label: 'Home', address: '', latitude: '', longitude: '' };

export function ProfileAddresses() {
  const [addresses, setAddresses] = useState<SavedAddress[]>([]);
  const [draft, setDraft] = useState<AddressDraft>(emptyDraft);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [locating, setLocating] = useState(false);
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const addressEditedDuringGeoRef = useRef(false);

  const refresh = async () => {
    setAddresses(await api<SavedAddress[]>('/addresses'));
  };

  useEffect(() => {
    refresh().catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Could not load saved addresses.'))
      .finally(() => setLoading(false));
  }, []);

  const reset = () => {
    setDraft(emptyDraft);
    setEditingId(null);
    setError('');
    setFieldErrors({});
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    const parsed = savedAddressSchema.safeParse(draft);
    if (!parsed.success) {
      setFieldErrors(zodFieldErrors(parsed.error));
      setError('Please fix the highlighted address fields.');
      return;
    }
    setFieldErrors({});
    setSaving(true);
    setError('');
    const latitude = draft.latitude.trim() ? Number(draft.latitude) : null;
    const longitude = draft.longitude.trim() ? Number(draft.longitude) : null;
    try {
      await api(editingId ? `/addresses/${encodeURIComponent(editingId)}` : '/addresses', {
        method: editingId ? 'PATCH' : 'POST',
        body: { label: draft.label.trim(), address: draft.address.trim(), latitude, longitude },
      });
      await refresh();
      reset();
      toast.success(editingId ? 'Address updated.' : 'Address saved.');
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not save this address.';
      setError(message);
      toast.error(message);
    } finally {
      setSaving(false);
    }
  };

  const useCurrentLocation = async () => {
    setError('');
    setLocating(true);
    addressEditedDuringGeoRef.current = false;
    try {
      const coords = await getCurrentCoordinates({
        denied: 'Location permission was denied. Allow it in your browser settings or enter the address manually.',
        failed: 'Could not get your location. Enter the address manually or try again.',
      });
      setDraft((current) => ({
        ...current,
        latitude: coords.latitude.toFixed(7),
        longitude: coords.longitude.toFixed(7),
      }));
      try {
        const readable = await reverseGeocodeAddress(coords.latitude, coords.longitude);
        if (!addressEditedDuringGeoRef.current) {
          setDraft((current) => ({ ...current, address: readable }));
          toast.success('Current location and street address captured. Review and save.');
        } else {
          toast.success('GPS pin added. Keeping the street address you entered.');
        }
      } catch {
        toast.success('GPS pin added. Enter or confirm the street address before saving.');
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not get your location.');
    } finally {
      setLocating(false);
    }
  };

  const edit = (address: SavedAddress) => {
    setEditingId(address.id);
    setDraft({
      label: address.label,
      address: address.address,
      latitude: address.latitude === null ? '' : String(address.latitude),
      longitude: address.longitude === null ? '' : String(address.longitude),
    });
    setError('');
  };

  const remove = async (address: SavedAddress) => {
    if (!window.confirm(`Delete the saved ${address.label} address?`)) return;
    setError('');
    try {
      await api(`/addresses/${encodeURIComponent(address.id)}`, { method: 'DELETE' });
      setAddresses((current) => current.filter((item) => item.id !== address.id));
      if (editingId === address.id) reset();
      toast.success('Address deleted.');
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not delete this address.';
      setError(message);
      toast.error(message);
    }
  };

  return <section id="profile-locations" className="profile-addresses" aria-labelledby="saved-addresses-title">
    <header className="section-header">
      <div><span className="eyebrow">YOUR LOCATIONS</span><h2 id="saved-addresses-title">Saved addresses — manual or GPS</h2></div>
      <span>{addresses.length} saved</span>
    </header>
    <p className="profile-editor-note">Enter an address manually, or tap GPS to attach your current coordinates. GPS is requested only when you choose it; the street address still needs to be entered or confirmed.</p>
    {loading ? <p role="status">Loading saved addresses…</p> : addresses.length > 0 && <div className="profile-address-list">
      {addresses.map((address) => <Surface className="profile-address-card" key={address.id}>
        <span className="notification-icon"><MapPin size={18} /></span>
        <div><b>{address.label}</b><p>{address.address}</p><small>{address.latitude !== null && address.longitude !== null ? <>GPS pin · {address.latitude.toFixed(5)}, {address.longitude.toFixed(5)} · <a href={`https://www.openstreetmap.org/?mlat=${address.latitude}&mlon=${address.longitude}#map=16/${address.latitude}/${address.longitude}`} target="_blank" rel="noreferrer">View map</a></> : 'No GPS pin saved'}</small></div>
        <div className="profile-address-actions">
          <Button kind="secondary" onClick={() => edit(address)}>Edit</Button>
          <Button kind="secondary" onClick={() => void remove(address)}>Delete</Button>
        </div>
      </Surface>)}
    </div>}
    <Surface className="profile-address-form-surface">
      <form className="profile-address-form" noValidate onSubmit={save}>
        <h3>{editingId ? 'Edit saved address' : 'Add a service address'}</h3>
        <div className="profile-edit-grid">
          <div>
            <Input label="Address label" required maxLength={80} value={draft.label} aria-invalid={Boolean(fieldErrors.label)} onChange={(event) => { setDraft({ ...draft, label: event.target.value }); if (fieldErrors.label) setFieldErrors((f) => ({ ...f, label: '' })); }} placeholder="Home, work, family…" />
            {fieldErrors.label && <p role="alert" className="form-error field-inline-error">{fieldErrors.label}</p>}
          </div>
          <div>
            <Input label="Street address and area" required minLength={4} maxLength={1000} value={draft.address} aria-invalid={Boolean(fieldErrors.address)} onChange={(event) => { if (locating) addressEditedDuringGeoRef.current = true; setDraft({ ...draft, address: event.target.value }); if (fieldErrors.address) setFieldErrors((f) => ({ ...f, address: '' })); }} placeholder="House number, street, area, city" />
            {fieldErrors.address && <p role="alert" className="form-error field-inline-error">{fieldErrors.address}</p>}
          </div>
          <div>
            <Input label="Latitude (optional)" type="number" min="-90" max="90" step="any" value={draft.latitude} aria-invalid={Boolean(fieldErrors.latitude)} onChange={(event) => { setDraft({ ...draft, latitude: event.target.value }); if (fieldErrors.latitude) setFieldErrors((f) => ({ ...f, latitude: '' })); }} />
            {fieldErrors.latitude && <p role="alert" className="form-error field-inline-error">{fieldErrors.latitude}</p>}
          </div>
          <div>
            <Input label="Longitude (optional)" type="number" min="-180" max="180" step="any" value={draft.longitude} aria-invalid={Boolean(fieldErrors.longitude)} onChange={(event) => { setDraft({ ...draft, longitude: event.target.value }); if (fieldErrors.longitude) setFieldErrors((f) => ({ ...f, longitude: '' })); }} />
            {fieldErrors.longitude && <p role="alert" className="form-error field-inline-error">{fieldErrors.longitude}</p>}
          </div>
        </div>
        <div className="profile-edit-actions">
          <Button kind="secondary" type="button" disabled={locating || saving} onClick={useCurrentLocation}>{locating ? 'Getting GPS location…' : 'Use current GPS location'}</Button>
          <Button type="submit" disabled={saving || locating}>{saving ? 'Saving…' : editingId ? 'Update address' : 'Save address'}</Button>
          {editingId && <Button kind="secondary" type="button" disabled={saving} onClick={reset}>Cancel edit</Button>}
        </div>
        {error && <p role="alert" className="form-error">{error}</p>}
      </form>
    </Surface>
  </section>;
}
