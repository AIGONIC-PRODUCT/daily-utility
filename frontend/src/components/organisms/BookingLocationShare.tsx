import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { Button } from '../ui/primitives';
import { api } from '../../services/api';

export function BookingLocationShare({ bookingId, onSharingChange }: { bookingId: string; onSharingChange?: (sharing: boolean) => void }) {
  const [sharing, setSharing] = useState(false);
  const [error, setError] = useState('');
  const [lastShared, setLastShared] = useState<Date | null>(null);
  const lastSentAt = useRef(0);

  useEffect(() => {
    if (!sharing) return;
    if (!navigator.geolocation) {
      setError('Location sharing is not available in this browser.');
      setSharing(false);
      onSharingChange?.(false);
      return;
    }

    const watchId = navigator.geolocation.watchPosition(async ({ coords }) => {
      if (Date.now() - lastSentAt.current < 10000) return;
      lastSentAt.current = Date.now();
      try {
        await api(`/bookings/${bookingId}/location`, {
          method: 'POST',
          body: { latitude: coords.latitude, longitude: coords.longitude, accuracy_m: coords.accuracy },
        });
        setLastShared(new Date());
        setError('');
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : 'Location update failed.');
        setSharing(false);
        onSharingChange?.(false);
      }
    }, (cause) => {
      setError(cause.message || 'Location permission was not granted.');
      setSharing(false);
      onSharingChange?.(false);
    }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 10000 });

    return () => navigator.geolocation.clearWatch(watchId);
  }, [bookingId, sharing]);

  const toggle = () => {
    setError('');
    if (!sharing) {
      lastSentAt.current = 0;
      setLastShared(null);
      toast.info('Location sharing stays on until you stop it or leave this booking.');
    }
    setSharing((current) => !current);
    onSharingChange?.(!sharing);
  };

  return <div className="location-sharing-control">
    <Button kind="secondary" aria-pressed={sharing} onClick={toggle}>{sharing ? 'Stop sharing my location' : 'Start sharing my location'}</Button>
    <small role="status">{error || (sharing ? lastShared ? `Sharing live location · updated ${lastShared.toLocaleTimeString()}` : 'Requesting location permission…' : 'Location is shared only while you opt in on this active booking.')}</small>
  </div>;
}
