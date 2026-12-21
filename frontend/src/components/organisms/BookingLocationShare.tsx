import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import type { Booking } from '../../features/types';
import { api, ApiError, isUnauthorizedError } from '../../services/api';
import { Button } from '../ui/primitives';

type SharedLocationPayload = NonNullable<Booking['location']>;

class GeolocationAccessError extends Error {
  code: number;

  constructor(message: string, code: number) {
    super(message);
    this.name = 'GeolocationAccessError';
    this.code = code;
  }
}

function formatGeoError(cause: GeolocationPositionError): string {
  if (cause.code === cause.PERMISSION_DENIED) {
    return 'Location permission denied. Please allow location access.';
  }
  if (cause.code === cause.TIMEOUT) {
    return 'Location request timed out. Please try again.';
  }
  return 'Your location is temporarily unavailable.';
}

function formatApiError(cause: unknown): string {
  if (cause instanceof GeolocationAccessError) {
    return cause.message;
  }
  if (isUnauthorizedError(cause)) {
    return 'Your session has expired. Please log in again.';
  }
  if (cause instanceof ApiError && cause.status === 0) {
    return 'Unable to connect to the server. Please try again.';
  }
  if (cause instanceof Error && /failed to fetch|networkerror|load failed/i.test(cause.message)) {
    return 'Unable to connect to the server. Please try again.';
  }
  return cause instanceof Error ? cause.message : 'Could not update your live location.';
}

function getPositionWithOptions(options: PositionOptions): Promise<GeolocationPosition> {
  return new Promise((resolve, reject) => {
    navigator.geolocation.getCurrentPosition(resolve, reject, options);
  });
}

async function readSinglePosition(): Promise<GeolocationPosition> {
  try {
    return await getPositionWithOptions({
      enableHighAccuracy: true,
      timeout: 15000,
      maximumAge: 10000,
    });
  } catch (cause) {
    if (cause && typeof cause === 'object' && 'code' in cause) {
      const geoError = cause as GeolocationPositionError;
      if (geoError.code === geoError.PERMISSION_DENIED) {
        throw new GeolocationAccessError(formatGeoError(geoError), geoError.code);
      }
      // Desktop browsers without GPS hardware often succeed with network/IP accuracy fallback.
      try {
        return await getPositionWithOptions({
          enableHighAccuracy: false,
          timeout: 10000,
          maximumAge: 30000,
        });
      } catch (fallbackCause) {
        if (fallbackCause && typeof fallbackCause === 'object' && 'code' in fallbackCause) {
          const fallbackGeo = fallbackCause as GeolocationPositionError;
          throw new GeolocationAccessError(formatGeoError(fallbackGeo), fallbackGeo.code);
        }
        throw new GeolocationAccessError('Your location is temporarily unavailable.', geoError.code);
      }
    }
    throw new GeolocationAccessError('Your location is temporarily unavailable.', 2);
  }
}

export function BookingLocationShare({
  bookingId,
  active = true,
  onSharingChange,
  onLocationUpdated,
  onLocationStopped,
}: {
  bookingId: string;
  active?: boolean;
  onSharingChange?: (sharing: boolean) => void;
  onLocationUpdated?: (location: SharedLocationPayload) => void;
  onLocationStopped?: () => void;
}) {
  const [sharing, setSharing] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState('');
  const [lastShared, setLastShared] = useState<Date | null>(null);
  const lastSentAt = useRef(0);
  const toggleLockRef = useRef(false);
  const inFlightUpdateRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const sendCoordinates = useCallback(async (coords: GeolocationCoordinates) => {
    if (!Number.isFinite(coords.latitude) || !Number.isFinite(coords.longitude)) {
      throw new GeolocationAccessError('Your location is temporarily unavailable.', 2);
    }
    const payload: { latitude: number; longitude: number; accuracy_m?: number } = {
      latitude: Number(coords.latitude.toFixed(7)),
      longitude: Number(coords.longitude.toFixed(7)),
    };
    if (coords.accuracy !== null && Number.isFinite(coords.accuracy) && coords.accuracy >= 0 && coords.accuracy <= 999999) {
      payload.accuracy_m = Number(coords.accuracy.toFixed(1));
    }
    const updated = await api<SharedLocationPayload>(`/bookings/${encodeURIComponent(bookingId)}/location`, {
      method: 'POST',
      body: payload,
    });
    if (!mountedRef.current) return updated;
    lastSentAt.current = Date.now();
    setLastShared(new Date());
    setError('');
    if (updated && Number.isFinite(updated.latitude) && Number.isFinite(updated.longitude)) {
      onLocationUpdated?.(updated);
    }
    return updated;
  }, [bookingId, onLocationUpdated]);

  const stopBackendSharing = useCallback(() => {
    void api(`/bookings/${encodeURIComponent(bookingId)}/location`, { method: 'DELETE' }).catch(() => undefined);
  }, [bookingId]);

  useEffect(() => {
    if (!active && sharing) {
      setSharing(false);
      onSharingChange?.(false);
      onLocationStopped?.();
    }
  }, [active, sharing, onSharingChange, onLocationStopped]);

  useEffect(() => {
    if (!sharing || !active) return;
    if (!navigator.geolocation) {
      setError('Location sharing is not available in this browser.');
      setSharing(false);
      onSharingChange?.(false);
      return;
    }

    const watchId = navigator.geolocation.watchPosition(
      async ({ coords }) => {
        if (inFlightUpdateRef.current || Date.now() - lastSentAt.current < 8000) return;
        inFlightUpdateRef.current = true;
        try {
          await sendCoordinates(coords);
        } catch (cause) {
          if (!mountedRef.current) return;
          const message = formatApiError(cause);
          setError(message);
          if (isUnauthorizedError(cause) || (cause instanceof ApiError && (cause.status === 403 || cause.status === 404 || cause.status === 409))) {
            setSharing(false);
            onSharingChange?.(false);
            onLocationStopped?.();
          }
        } finally {
          inFlightUpdateRef.current = false;
        }
      },
      (geoCause) => {
        if (!mountedRef.current) return;
        setError(formatGeoError(geoCause));
        if (geoCause.code === geoCause.PERMISSION_DENIED) {
          setSharing(false);
          onSharingChange?.(false);
          onLocationStopped?.();
        }
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 10000 },
    );

    return () => navigator.geolocation.clearWatch(watchId);
  }, [active, onLocationStopped, onSharingChange, sendCoordinates, sharing]);

  const toggle = async () => {
    if (toggleLockRef.current || starting) return;
    if (sharing) {
      setSharing(false);
      setError('');
      onSharingChange?.(false);
      onLocationStopped?.();
      stopBackendSharing();
      return;
    }

    setError('');
    if (!navigator.geolocation) {
      setError('Location sharing is not available in this browser.');
      return;
    }
    if (window.isSecureContext === false && !['localhost', '127.0.0.1'].includes(window.location.hostname)) {
      setError('Live GPS sharing requires a secure HTTPS connection.');
      return;
    }

    toggleLockRef.current = true;
    setStarting(true);
    try {
      const position = await readSinglePosition();
      await sendCoordinates(position.coords);
      if (!mountedRef.current) return;
      setSharing(true);
      onSharingChange?.(true);
      toast.info('Location sharing stays on until you stop it or leave this booking.');
    } catch (cause) {
      if (!mountedRef.current) return;
      const message = formatApiError(cause);
      setError(message);
      setSharing(false);
      onSharingChange?.(false);
    } finally {
      toggleLockRef.current = false;
      if (mountedRef.current) {
        setStarting(false);
      }
    }
  };

  return (
    <div className="location-sharing-control">
      <Button
        kind="secondary"
        aria-pressed={sharing}
        disabled={starting}
        onClick={() => void toggle()}
      >
        {starting
          ? 'Starting location sharing…'
          : sharing
            ? 'Stop sharing my location'
            : 'Start sharing my location'}
      </Button>
      <small role={error ? 'alert' : 'status'} className={error ? 'form-error' : undefined}>
        {error || (
          sharing
            ? lastShared
              ? `Sharing live location · updated ${lastShared.toLocaleTimeString()}`
              : 'Sharing live location…'
            : 'Location is shared only while you opt in on this active booking.'
        )}
      </small>
    </div>
  );
}
