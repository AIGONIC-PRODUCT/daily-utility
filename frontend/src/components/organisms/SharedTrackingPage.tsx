import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { CalendarDays, Clock3, ExternalLink, MapPin, ShieldCheck, Smartphone, Star } from 'lucide-react';
import { API_URL } from '../../services/api';
import { Status, Surface } from '../ui/primitives';
import { BookingLocationMap } from './BookingLocationMap';
import { tx } from '../../i18n';

interface SharedTrackingWorker {
  name: string;
  category: string;
  verified?: boolean;
  rating?: number | null;
  review_count?: number;
  profile_photo_url?: string | null;
}

interface SharedTrackingLocation {
  latitude: number;
  longitude: number;
  accuracy_m?: number | null;
  distance_km?: number | null;
  eta_minutes?: number | null;
  updated_at?: string;
}

interface SharedTrackingData {
  booking_code: string;
  service_name: string;
  category?: string;
  status: string;
  booking_type: 'instant' | 'scheduled';
  scheduled_at?: string;
  service_location: string;
  worker: SharedTrackingWorker | null;
  tracking_active: boolean;
  location: SharedTrackingLocation | null;
  expires_at?: string | null;
  updated_at?: string | null;
}

function initials(name?: string) {
  return (name || 'DU')
    .split(' ')
    .map((part) => part[0])
    .slice(0, 2)
    .join('')
    .toUpperCase();
}

function formatScheduledDate(iso?: string, lang = 'en') {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString(lang === 'en' ? 'en-GB' : lang, {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
}

function formatScheduledTime(iso?: string) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d
    .toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', hour12: true })
    .replace(/\b(am|pm)\b/i, (m) => m.toUpperCase());
}

export function SharedTrackingPage() {
  const { i18n } = useTranslation();
  const { token = '' } = useParams();
  const [data, setData] = useState<SharedTrackingData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [liveLocation, setLiveLocation] = useState<SharedTrackingLocation | null>(null);

  const loadTracking = async () => {
    if (!token.trim()) {
      setError(tx('Shared booking link is invalid or unavailable.'));
      setLoading(false);
      return;
    }
    try {
      const response = await fetch(`${API_URL}/track/${encodeURIComponent(token.trim())}`, {
        credentials: 'omit',
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        setData(null);
        setLiveLocation(null);
        setError(
          typeof body?.detail === 'string' && body.detail.trim()
            ? tx(body.detail)
            : tx('This shared tracking link has expired or been revoked.'),
        );
        return;
      }
      const next = body as SharedTrackingData;
      setData(next);
      setLiveLocation(next.tracking_active ? next.location : null);
      setError('');
    } catch {
      setError((prev) => prev || tx('Unable to connect to the server. Please try again.'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setLoading(true);
    setError('');
    void loadTracking();
  }, [token]);

  const terminalStatus = Boolean(data && ['completed', 'closed', 'cancelled'].includes(data.status));

  useEffect(() => {
    if (!token.trim() || error || terminalStatus) return undefined;
    const poll = window.setInterval(() => {
      void loadTracking();
    }, 5000);
    return () => window.clearInterval(poll);
  }, [token, error, terminalStatus]);

  useEffect(() => {
    if (!token.trim() || error || terminalStatus) return undefined;
    let socket: WebSocket | undefined;
    try {
      const apiUrl = new URL(API_URL, window.location.origin);
      const wsProtocol = apiUrl.protocol === 'https:' ? 'wss:' : 'ws:';
      const socketUrl = new URL(`${apiUrl.pathname}/ws/track/${encodeURIComponent(token.trim())}`, apiUrl);
      socketUrl.protocol = wsProtocol;
      socket = new WebSocket(socketUrl);
      socket.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data) as { type?: string; data?: SharedTrackingLocation | null };
          if (msg.type === 'location') {
            setLiveLocation(msg.data ?? null);
            setData((prev) => (prev ? { ...prev, tracking_active: Boolean(msg.data), location: msg.data ?? null } : prev));
          } else if (msg.type === 'booking_update') {
            void loadTracking();
          }
        } catch {
          // Ignore malformed WS events.
        }
      };
    } catch {
      // Fall back to periodic polling cleanly.
    }
    return () => socket?.close();
  }, [token, error, terminalStatus]);

  if (loading) {
    return (
      <div className="screen-stack shared-tracking-wrap">
        <Surface className="shared-tracking-card">
          <p role="status">{tx('Loading live booking tracking…')}</p>
        </Surface>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="screen-stack shared-tracking-wrap">
        <Surface className="shared-tracking-card shared-tracking-error">
          <span className="eyebrow">{tx('SHARED TRACKING')}</span>
          <h1>{tx('Tracking Link Unavailable')}</h1>
          <p role="alert">{error || tx('This shared tracking link has expired or been revoked.')}</p>
          <Link className="button button-primary" to="/">
            {tx('Open Daily Utility')}
          </Link>
        </Surface>
      </div>
    );
  }

  const isFindingWorker = ['pending', 'assigned'].includes(data.status);
  const isInstant = data.booking_type === 'instant';
  const activeTrackingWindow = ['accepted', 'on_the_way', 'arrived', 'in_progress'].includes(data.status);
  const displayedLocation = activeTrackingWindow ? (liveLocation ?? data.location) : null;
  const statusDisplayLabel = isFindingWorker ? 'Finding Worker' : data.status;
  const deepLinkHref = `dailyutility://track/${encodeURIComponent(token)}`;

  return (
    <div className="screen-stack shared-tracking-wrap">
      <Surface className="shared-app-banner">
        <div>
          <b>{tx('Live Booking Tracker')}</b>
          <small>{tx('Read-only status and live location updates — refreshes automatically.')}</small>
        </div>
        <a className="button button-secondary" href={deepLinkHref}>
          <Smartphone size={15} /> {tx('Open in Daily Utility App')} <ExternalLink size={14} />
        </a>
      </Surface>

      <Surface className="shared-tracking-card">
        <div className="shared-tracking-head">
          <div>
            <span className="eyebrow">{tx('BOOKING ID')}: {data.booking_code}</span>
            <h1>{tx(data.service_name)}</h1>
          </div>
          <Status value={statusDisplayLabel} />
        </div>

        <div className="shared-tracking-meta">
          <div className="shared-meta-row">
            <MapPin size={16} />
            <div>
              <small>{tx('Service location')}</small>
              <b>{data.service_location}</b>
            </div>
          </div>

          <div className="shared-meta-row">
            {isInstant ? <Clock3 size={16} /> : <CalendarDays size={16} />}
            <div>
              <small>{tx('Booking Type')}: {tx(isInstant ? 'INSTANT' : 'SCHEDULED')}</small>
              {isInstant ? (
                <b>{tx('NOW')}</b>
              ) : (
                <b>{formatScheduledDate(data.scheduled_at, i18n.language)} · {formatScheduledTime(data.scheduled_at)}</b>
              )}
            </div>
          </div>
        </div>
      </Surface>

      <Surface className="shared-tracking-card">
        <span className="eyebrow">{tx('ASSIGNED PROFESSIONAL')}</span>
        {data.worker ? (
          <div className="shared-worker-profile">
            {data.worker.profile_photo_url ? (
              <img
                className="avatar worker-avatar-photo"
                src={`${API_URL.replace(/\/api$/, '')}${data.worker.profile_photo_url}`}
                alt={data.worker.name}
              />
            ) : (
              <span className="avatar">{initials(data.worker.name)}</span>
            )}
            <div className="shared-worker-copy">
              <div className="shared-worker-title">
                <b>{data.worker.name}</b>
                {data.worker.verified && (
                  <span className="shared-verified-pill">
                    <ShieldCheck size={13} /> {tx('Verified')}
                  </span>
                )}
              </div>
              <small>{tx(data.worker.category || data.category || '')}</small>
              {data.worker.rating != null && (
                <span className="rating">
                  <Star size={14} fill="currentColor" /> {data.worker.rating}{' '}
                  <i>({tx('{{count}} reviews', { count: data.worker.review_count || 0 })})</i>
                </span>
              )}
            </div>
          </div>
        ) : (
          <p className="shared-waiting-note" role="status">
            {data.status === 'cancelled'
              ? tx('This booking was cancelled before a professional arrived.')
              : tx('Finding an available professional for this service request…')}
          </p>
        )}
      </Surface>

      <Surface className="shared-tracking-card">
        <span className="eyebrow">{tx('LIVE GPS TRACKING')}</span>
        {terminalStatus ? (
          <p className="shared-waiting-note" role="status">
            {data.status === 'cancelled'
              ? tx('Booking cancelled. Live tracking has stopped.')
              : tx('Service completed. Live tracking has ended.')}
          </p>
        ) : displayedLocation ? (
          <BookingLocationMap
            bookingId={data.booking_code}
            status={data.status}
            initialLocation={displayedLocation}
            destinationAddress={data.service_location}
            managed
          />
        ) : (
          <p className="shared-waiting-note" role="status">
            {activeTrackingWindow
              ? tx('Waiting for the professional to start sharing live location…')
              : tx('Live location will appear once the professional accepts and begins heading to the location.')}
          </p>
        )}
      </Surface>
    </div>
  );
}
