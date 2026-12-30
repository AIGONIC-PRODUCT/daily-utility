import { useState, type FormEvent } from 'react';
import { AlertCircle, Check, Edit3, MapPin, RefreshCw, X } from 'lucide-react';
import { toast } from 'sonner';
import { tx } from '../../i18n';
import { useAuthStore } from '../../features/auth/auth-store';
import {
  detectAndSaveCurrentLocation,
  saveManualLocation,
  useLiveLocationStore,
} from '../../features/location/live-location-store';
import { Button, Input } from './primitives';

function useLocationSave() {
  const user = useAuthStore((s) => s.user);
  return {
    persist: Boolean(user),
    onSaved: (saved: { latitude: number | null; longitude: number | null; address: string; updated_at?: string | null }) => {
      // Read latest auth state so a slow GPS save finishing after logout never re-authenticates.
      const { user: current, setUser } = useAuthStore.getState();
      if (current) setUser({ ...current, saved_location: saved });
      toast.success(tx('Location saved to your profile.'));
    },
  };
}

export function TopLocationChip() {
  const { status, label, refreshing } = useLiveLocationStore();
  const { persist, onSaved } = useLocationSave();
  const isError = status === 'denied' || status === 'unavailable' || status === 'timeout' || status === 'error';
  const hasLocation = status === 'active' || status === 'saved';
  const displayText = hasLocation ? label : status === 'loading' ? tx('Detecting location…') : tx(label);

  return (
    <button
      type="button"
      className={`location-chip ${hasLocation ? 'is-live' : ''} ${isError ? 'is-error' : ''}`}
      aria-label={tx('Your location: {{location}}. Click to update using GPS.', { location: displayText })}
      title={tx('Click to update your location using GPS')}
      onClick={() => void detectAndSaveCurrentLocation({ persist, onSaved })}
    >
      <MapPin size={16} />
      {hasLocation && <i className="location-live-dot" aria-hidden="true" />}
      <span>{displayText}</span>
      <RefreshCw size={13} className={refreshing ? 'is-spinning' : ''} aria-hidden="true" />
    </button>
  );
}

export function HomeLiveLocationBar() {
  const { status, label, detail, coords, refreshing } = useLiveLocationStore();
  const { persist, onSaved } = useLocationSave();
  const [editing, setEditing] = useState(false);
  const [manualText, setManualText] = useState('');
  const [manualError, setManualError] = useState('');
  const [saving, setSaving] = useState(false);
  const isError = status === 'denied' || status === 'unavailable' || status === 'timeout' || status === 'error';
  const hasLocation = status === 'active' || status === 'saved';
  const isLoading = status === 'loading' || refreshing;

  const eyebrow =
    status === 'active'
      ? tx('CURRENT LOCATION')
      : status === 'saved'
        ? tx('SAVED LOCATION')
        : isError
          ? tx('LOCATION ACCESS')
          : tx('YOUR LOCATION');

  const openEdit = () => {
    setManualText(hasLocation ? label : '');
    setManualError('');
    setEditing(true);
  };

  const submitManual = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    if (manualText.trim().length < 3) {
      setManualError(tx('Enter a location or area (at least 3 characters).'));
      return;
    }
    setSaving(true);
    setManualError('');
    try {
      const saved = await saveManualLocation(manualText, manualText.trim() === label ? coords : null, persist);
      onSaved(saved);
      setEditing(false);
    } catch (err) {
      setManualError(err instanceof Error ? err.message : tx('Could not save location.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="live-location-section" aria-label={tx('Your service location')}>
      <div className="live-location-row">
        <button
          type="button"
          className={`live-location-bar ${hasLocation ? 'is-live' : ''} ${isError ? 'is-error' : ''}`}
          onClick={() => void detectAndSaveCurrentLocation({ persist, onSaved })}
          aria-live="polite"
        >
          <span className="live-location-pin" aria-hidden="true">
            {isError ? <AlertCircle size={17} /> : <MapPin size={17} />}
            {hasLocation && <i className="location-live-dot" />}
          </span>
          <span className="live-location-copy">
            <small>{eyebrow}</small>
            <b>{hasLocation ? label : tx(label)}</b>
            <em>{detail}</em>
          </span>
          <span className="live-location-action">
            <RefreshCw size={14} className={isLoading ? 'is-spinning' : ''} />
            <span>{isError ? tx('Retry') : isLoading ? tx('Locating') : hasLocation ? tx('Update GPS') : tx('Use GPS')}</span>
          </span>
        </button>
        <button
          type="button"
          className="live-location-edit-btn"
          aria-label={tx('Edit location manually')}
          title={tx('Enter location manually')}
          onClick={openEdit}
        >
          <Edit3 size={16} />
          <span>{tx('Edit')}</span>
        </button>
      </div>
      {editing && (
        <form className="live-location-manual-form" onSubmit={submitManual}>
          <Input
            label={tx('Enter your area, street, or city')}
            value={manualText}
            required
            minLength={3}
            maxLength={1000}
            placeholder={tx('e.g., RS Puram, Coimbatore')}
            onChange={(event) => {
              setManualText(event.target.value);
              if (manualError) setManualError('');
            }}
          />
          {manualError && <p className="form-error field-inline-error" role="alert">{manualError}</p>}
          <div className="live-location-manual-actions">
            <Button type="submit" disabled={saving}>
              <Check size={15} /> {saving ? tx('Saving…') : tx('Save location')}
            </Button>
            <Button type="button" kind="secondary" disabled={saving} onClick={() => setEditing(false)}>
              <X size={15} /> {tx('Cancel')}
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
