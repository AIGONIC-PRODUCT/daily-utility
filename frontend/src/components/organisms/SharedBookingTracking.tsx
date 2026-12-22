import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  CalendarDays, Check, Clock3, ExternalLink, MapPin, ShieldCheck,
  Smartphone, Star, Wrench, AlertTriangle, Radio,
} from 'lucide-react';
import { API_URL, ApiError, api } from '../../services/api';
import { Button, Status, Surface } from '../ui/primitives';
import { BookingLocationMap } from './BookingLocationMap';
import { tx } from '../../i18n';

interface PublicTrackingLocation {
  latitude: number;
  longitude: number;
  accuracy_m?: number | null;
  distance_km?: number | null;
  eta_minutes?: number | null;
  updated_at?: string;
}

interface PublicTrackingPayload {
  booking_code: string;
  service_name: string;
  service_category: string;
  status: string;
  booking_type: 'instant' | 'scheduled';
  scheduled_at: string;
  service_location: string;
  worker: {
    name: string;
    category: string;
    verified: boolean;
    rating: number | null;
    review_count: number;
    avatar_url: string | null;
  } | null;
  tracking_active: boolean;
  location: PublicTrackingLocation | null;
  updated_at: string;
  expires_at: string;
}

const PROGRESS_STEPS = [
  { key: 'pending', label: 'Finding Worker' },
  { key: 'accepted', label: 'Accepted' },
  { key: 'on_the_way', label: 'On the Way' },
  { key: 'arrived', label: 'Arrived' },
  { key: 'in_progress', label: 'In Progress' },
  { key: 'completed', label: 'Completed' },
] as const;

function initials(name?: string) {
  return (name || 'DU').split(' ').map((part) => part[0]).slice(0, 2).join('').toUpperCase();
}

function formatDate(iso: string, lang: string) {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '';
  return parsed.toLocaleDateString(lang === 'en' ? 'en-GB' : lang, {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
}

function formatTime(iso: string) {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '';
  return parsed
    .toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', hour12: true })
    .replace(/\b(am|pm)\b/i, (m) => m.toUpperCase());
}

export function SharedBookingTracking() {
  const { i18n } = useTranslation();
  const { token = '' } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [liveLocation, setLiveLocation] = useState<PublicTrackingLocation | null | undefined>(undefined);
  const [revokedBySocket, setRevokedBySocket] = useState(false);

  const trackingQuery = useQuery({
    queryKey: ['shared-booking-track', token],
    queryFn: () => api<PublicTrackingPayload>(`/track/${encodeURIComponent(token)}`, { skipAuth: true }),
    enabled: Boolean(token) && !revokedBySocket,
    refetchInterval: (query) => {
      if (revokedBySocket) return false;
      const err = query.state.error;
      if (err instanceof ApiError && (err.status === 404 || err.status === 410)) return false;
      const status = query.state.data?.status;
      if (status && ['completed', 'closed', 'cancelled'].includes(status)) return false;
      return 8000;
    },
    retry: (count, error) => {
      if (error instanceof ApiError && (error.status === 404 || error.status === 410)) return false;
      return count < 2;
    },
  });

  useEffect(() => {
    setRevokedBySocket(false);
    setLiveLocation(undefined);
  }, [token]);

  useEffect(() => {
    if (!token || revokedBySocket) return undefined;
    const status = trackingQuery.data?.status;
    if (status && ['completed', 'closed', 'cancelled'].includes(status)) return undefined;

    const apiUrl = new URL(API_URL, window.location.origin);
    const wsProto = apiUrl.protocol === 'https:' ? 'wss:' : 'ws:';
    const socketUrl = new URL(`${apiUrl.pathname}/ws/track/${encodeURIComponent(token)}`, apiUrl);
    socketUrl.protocol = wsProto;

    const socket = new WebSocket(socketUrl);
    socket.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data) as {
          type?: string;
          data?: PublicTrackingLocation | null;
        };
        if (message.type === 'share_revoked') {
          setRevokedBySocket(true);
          return;
        }
        if (message.type === 'location') {
          setLiveLocation(message.data ?? null);
        } else if (message.type === 'booking_update') {
          void queryClient.invalidateQueries({ queryKey: ['shared-booking-track', token] });
        }
      } catch {
        // Keep current tracking view on malformed payloads.
      }
    };
    return () => socket.close();
  }, [token, revokedBySocket, trackingQuery.data?.status, queryClient]);

  const data = trackingQuery.data;
  const activeStatus = data?.status || '';
  const isTerminal = ['completed', 'closed', 'cancelled'].includes(activeStatus);
  const currentLocation = isTerminal
    ? null
    : (liveLocation !== undefined ? liveLocation : data?.location ?? null);
  const isLiveTrackingOn = Boolean(
    data
    && ['accepted', 'on_the_way', 'arrived', 'in_progress'].includes(activeStatus)
    && currentLocation,
  );
  const deepLinkUrl = `dailyutility://track/${encodeURIComponent(token)}`;
  const isAndroid = typeof navigator !== 'undefined' && /android/i.test(navigator.userAgent);

  if (!token || revokedBySocket || trackingQuery.error) {
    const err = trackingQuery.error;
    const message = revokedBySocket
      ? tx('This share link has been revoked by the booking owner.')
      : err instanceof Error
      ? err.message
      : tx('This tracking link is invalid or no longer available.');
    return (
      <div className="shared-track-shell">
        <Surface className="shared-track-error-card">
          <span className="shared-track-error-icon"><AlertTriangle size={24} /></span>
          <h1>{tx('Tracking link unavailable')}</h1>
          <p>{message}</p>
          <Button onClick={() => navigate('/')}>{tx('Go to Daily Utility')}</Button>
        </Surface>
      </div>
    );
  }

  if (trackingQuery.isPending || !data) {
    return (
      <div className="shared-track-shell">
        <Surface className="shared-track-card">
          <p role="status">{tx('Loading live booking status…')}</p>
        </Surface>
      </div>
    );
  }

  const normalizedStep = activeStatus === 'closed'
    ? 'completed'
    : activeStatus === 'assigned'
    ? 'accepted'
    : activeStatus;
  const stepIndex = PROGRESS_STEPS.findIndex((item) => item.key === normalizedStep);

  return (
    <div className="shared-track-shell">
      <div className="shared-track-stack">
        {isAndroid && (
          <Surface className="shared-app-banner">
            <div className="shared-app-banner-copy">
              <Smartphone size={18} />
              <div>
                <b>{tx('Open in Daily Utility App')}</b>
                <small>{tx('Have the Android app installed? Open this live booking directly in the app.')}</small>
              </div>
            </div>
            <a className="button button-secondary" href={deepLinkUrl}>
              {tx('Open App')} <ExternalLink size={14} />
            </a>
          </Surface>
        )}

        <Surface className="shared-track-card">
          <div className="shared-track-header">
            <div>
              <span className="shared-readonly-pill"><ShieldCheck size={14} /> {tx('Read-Only Live Tracking')}</span>
              <h1>{tx(data.service_name)}</h1>
              <small className="shared-track-code">
                {tx('Booking ID')}: <b>{data.booking_code}</b> · {tx(data.service_category)}
              </small>
            </div>
            <Status value={data.status === 'pending' ? 'pending' : data.status} />
          </div>

          {data.status === 'cancelled' ? (
            <div className="shared-track-banner is-cancelled" role="status">
              <AlertTriangle size={17} />
              <span>{tx('Booking Cancelled')} — {tx('This booking was cancelled. Live tracking is stopped.')}</span>
            </div>
          ) : (
            <ol className="shared-progress-steps" aria-label={tx('Booking progress')}>
              {PROGRESS_STEPS.map((step, idx) => {
                const done = stepIndex >= idx;
                const current = stepIndex === idx;
                return (
                  <li key={step.key} className={`${done ? 'is-done' : ''} ${current ? 'is-current' : ''}`}>
                    <span className="shared-step-dot">{done ? <Check size={12} /> : idx + 1}</span>
                    <small>{tx(step.label)}</small>
                  </li>
                );
              })}
            </ol>
          )}

          <div className="shared-meta-grid">
            <div className="shared-meta-item">
              <Clock3 size={16} />
              <div>
                <small>{tx('Booking Type')}</small>
                <b>
                  {data.booking_type === 'instant'
                    ? `${tx('INSTANT')} · ${tx('NOW')}`
                    : `${tx('SCHEDULED')} · ${formatDate(data.scheduled_at, i18n.language)} · ${formatTime(data.scheduled_at)}`}
                </b>
              </div>
            </div>
            <div className="shared-meta-item">
              <MapPin size={16} />
              <div>
                <small>{tx('Service Area')}</small>
                <b>{data.service_location}</b>
              </div>
            </div>
          </div>
        </Surface>

        <Surface className="shared-track-card">
          {data.worker ? (
            <div className="shared-worker-card">
              {data.worker.avatar_url ? (
                <img
                  className="avatar worker-avatar-photo"
                  src={`${API_URL.replace(/\/api$/, '')}${data.worker.avatar_url}`}
                  alt={data.worker.name}
                />
              ) : (
                <span className="avatar">{initials(data.worker.name)}</span>
              )}
              <div className="shared-worker-info">
                <div className="shared-worker-name-row">
                  <b>{data.worker.name}</b>
                  {data.worker.verified && (
                    <span className="verified-pill"><ShieldCheck size={13} /> {tx('Verified Professional')}</span>
                  )}
                </div>
                <small><Wrench size={13} /> {tx(data.worker.category)}</small>
                {data.worker.rating !== null && (data.worker.review_count ?? 0) > 0 && (
                  <span className="rating">
                    <Star size={14} fill="currentColor" /> {data.worker.rating}
                    <i> ({tx('{{count}} reviews', { count: data.worker.review_count })})</i>
                  </span>
                )}
              </div>
            </div>
          ) : (
            <div className="shared-waiting-box" role="status">
              <Radio size={18} />
              <div>
                <b>{tx('Finding a Worker')}</b>
                <p>{tx('We received this request and are matching an available verified professional.')}</p>
              </div>
            </div>
          )}
        </Surface>

        <Surface className="shared-track-card">
          {isTerminal ? (
            <div className="shared-waiting-box" role="status">
              <Check size={18} />
              <div>
                <b>{data.status === 'cancelled' ? tx('Booking Cancelled') : tx('Service Completed')}</b>
                <p>
                  {data.status === 'cancelled'
                    ? tx('Live tracking stopped because this booking was cancelled.')
                    : tx('This service is finished and live location sharing has stopped.')}
                </p>
              </div>
            </div>
          ) : isLiveTrackingOn && currentLocation ? (
            <BookingLocationMap
              bookingId={data.booking_code}
              status={data.status}
              initialLocation={currentLocation}
              destinationAddress={data.service_location}
              managed
            />
          ) : (
            <div className="shared-waiting-box" role="status">
              <MapPin size={18} />
              <div>
                <b>{tx('Live GPS Tracking')}</b>
                <p>
                  {data.worker
                    ? tx('Live map will appear automatically once the professional starts sharing their location.')
                    : tx('Live tracking begins after a professional accepts this booking and shares their location.')}
                </p>
              </div>
            </div>
          )}
          <small className="shared-privacy-note">
            <CalendarDays size={13} /> {tx('Last updated')}: {new Date(data.updated_at).toLocaleString()} · {tx('Read-only link; OTPs, contact numbers, and payment details are private.')}
          </small>
        </Surface>
      </div>
    </div>
  );
}
