import { useEffect, useState } from 'react';
import { MapPin } from 'lucide-react';
import { api, buildApiWebSocketUrl, connectResilientSocket, getAccessToken } from '../../services/api';
import { tx } from '../../i18n';

type Coordinates = { latitude: number; longitude: number; distance_km?: number | null; eta_minutes?: number | null; updated_at?: string } | null;

const isValidLocation = (location: Coordinates): location is NonNullable<Coordinates> =>
  location !== null
  && Number.isFinite(location.latitude)
  && Number.isFinite(location.longitude)
  && Math.abs(location.latitude) <= 90
  && Math.abs(location.longitude) <= 180;

export function BookingLocationMap({ bookingId, status, initialLocation, destinationAddress, managed = false }: {
  bookingId: string;
  status: string;
  initialLocation: Coordinates;
  destinationAddress: string;
  managed?: boolean;
}) {
  const [location, setLocation] = useState(initialLocation);
  const [temporarilyUnavailable, setTemporarilyUnavailable] = useState(false);

  useEffect(() => {
    setLocation(initialLocation);
    if (isValidLocation(initialLocation)) setTemporarilyUnavailable(false);
  }, [initialLocation]);

  useEffect(() => {
    if (managed || !['accepted', 'on_the_way', 'arrived', 'in_progress'].includes(status)) return;
    const token = getAccessToken();
    if (!token) return;

    let stopped = false;
    let pollTimer = 0;

    const pollLocation = async () => {
      try {
        const nextLocation = await api<Coordinates & { location?: null }>(`/bookings/${encodeURIComponent(bookingId)}/location`);
        if (stopped || !nextLocation) return;
        if (nextLocation.location === null) {
          setLocation(null);
          setTemporarilyUnavailable(false);
        } else if (isValidLocation(nextLocation)) {
          setLocation(nextLocation);
          setTemporarilyUnavailable(false);
        }
      } catch {
        if (!stopped) setTemporarilyUnavailable(true);
      }
    };

    const cleanupSocket = connectResilientSocket({
      url: buildApiWebSocketUrl(`/ws/bookings/${encodeURIComponent(bookingId)}/location`, token),
      onOpen: () => {
        setTemporarilyUnavailable(false);
        if (pollTimer) {
          window.clearInterval(pollTimer);
          pollTimer = 0;
        }
      },
      onFallback: () => {
        if (stopped || pollTimer) return;
        void pollLocation();
        pollTimer = window.setInterval(() => {
          void pollLocation();
        }, 8000);
      },
      onMessage: (event) => {
        try {
          const message = JSON.parse(event.data) as { type?: string; data?: Coordinates };
          if (message.type === 'location') {
            const nextLocation = message.data ?? null;
            if (nextLocation === null) {
              setLocation(null);
              setTemporarilyUnavailable(false);
            } else if (isValidLocation(nextLocation)) {
              setLocation(nextLocation);
              setTemporarilyUnavailable(false);
            }
          }
        } catch {
          return;
        }
      },
    });

    return () => {
      stopped = true;
      window.clearInterval(pollTimer);
      cleanupSocket();
    };
  }, [bookingId, status, managed]);

  if (!isValidLocation(location)) {
    return (
      <p role="status">
        {temporarilyUnavailable
          ? 'Live location is temporarily unavailable. Waiting for updates…'
          : 'Live map appears when your professional shares their location.'}
      </p>
    );
  }

  const { latitude, longitude } = location;
  const mapProvider = import.meta.env.VITE_MAP_PROVIDER;
  const googleKey = import.meta.env.VITE_GOOGLE_MAPS_EMBED_API_KEY;
  const googleSelected = mapProvider === 'google';
  const googleEmbedEnabled = googleSelected && Boolean(googleKey);
  const embedUrl = googleEmbedEnabled
    ? `https://www.google.com/maps/embed/v1/place?key=${encodeURIComponent(googleKey || '')}&q=${latitude},${longitude}&zoom=15`
    : `https://www.openstreetmap.org/export/embed.html?bbox=${longitude - 0.01}%2C${latitude - 0.01}%2C${longitude + 0.01}%2C${latitude + 0.01}&layer=mapnik&marker=${latitude}%2C${longitude}`;
  const openMapUrl = googleSelected && destinationAddress
    ? `https://www.google.com/maps/dir/?api=1&origin=${latitude},${longitude}&destination=${encodeURIComponent(destinationAddress)}&travelmode=driving`
    : googleSelected
    ? `https://www.google.com/maps/search/?api=1&query=${latitude},${longitude}`
    : `https://www.openstreetmap.org/?mlat=${latitude}&mlon=${longitude}#map=16/${latitude}/${longitude}`;

  return <section className="booking-map" aria-label={tx('Professional location map')}>
    <h2><MapPin size={18} /> {tx('Professional location')} {location.distance_km != null && <span className="status">{location.distance_km} km · ~{location.eta_minutes ?? 10} {tx('min ETA')}</span>}</h2>
    <iframe title={`${googleEmbedEnabled ? 'Google Maps' : 'OpenStreetMap'} showing the professional's shared location`} src={embedUrl} loading="lazy" referrerPolicy="no-referrer" />
    <p>{tx('Location is shared by the assigned professional during an active booking.')} {tx('Map tiles are provided by')} {googleEmbedEnabled ? 'Google Maps' : 'OpenStreetMap'}.</p>
    <a href={openMapUrl} target="_blank" rel="noreferrer">{googleSelected && destinationAddress ? tx('Open directions and ETA in Google Maps') : tx('Open map in a new tab')}</a>
    {googleSelected && destinationAddress && <small>{tx('Opening directions sends the booking destination area and shared location to Google Maps.')}</small>}
    {googleSelected && !googleKey && <small>Google map embedding needs a domain-restricted VITE_GOOGLE_MAPS_EMBED_API_KEY; directions can still open in Google Maps.</small>}
    {location.updated_at && <small>{tx('Last updated')} {new Date(location.updated_at).toLocaleString()}</small>}
  </section>;
}
