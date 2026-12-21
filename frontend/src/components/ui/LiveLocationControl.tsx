import { AlertCircle, MapPin, RefreshCw } from 'lucide-react';
import { tx } from '../../i18n';
import { refreshLiveLocation, useLiveLocationStore } from '../../features/location/live-location-store';

export function TopLocationChip() {
  const { status, label, refreshing } = useLiveLocationStore();
  const isError = status === 'denied' || status === 'unavailable' || status === 'timeout' || status === 'error';
  const displayText =
    status === 'active'
      ? label
      : status === 'loading' || status === 'idle'
        ? tx('Detecting location…')
        : tx(label);

  return (
    <button
      type="button"
      className={`location-chip ${status === 'active' ? 'is-live' : ''} ${isError ? 'is-error' : ''}`}
      aria-label={tx('Current live location: {{location}}. Click to refresh.', { location: displayText })}
      title={tx('Click to refresh live GPS location')}
      onClick={() => refreshLiveLocation()}
    >
      <MapPin size={16} />
      {status === 'active' && <i className="location-live-dot" aria-hidden="true" />}
      <span>{displayText}</span>
      <RefreshCw size={13} className={refreshing ? 'is-spinning' : ''} aria-hidden="true" />
    </button>
  );
}

export function HomeLiveLocationBar() {
  const { status, label, detail, refreshing } = useLiveLocationStore();
  const isError = status === 'denied' || status === 'unavailable' || status === 'timeout' || status === 'error';
  const isLoading = status === 'loading' || status === 'idle' || refreshing;

  const eyebrow =
    status === 'active'
      ? tx('LIVE LOCATION')
      : isError
        ? tx('LOCATION ACCESS')
        : tx('LOCATING GPS');

  return (
    <section className="live-location-section" aria-label={tx('Current live location')}>
      <button
        type="button"
        className={`live-location-bar ${status === 'active' ? 'is-live' : ''} ${isError ? 'is-error' : ''}`}
        onClick={() => refreshLiveLocation()}
        aria-live="polite"
      >
        <span className="live-location-pin" aria-hidden="true">
          {isError ? <AlertCircle size={17} /> : <MapPin size={17} />}
          {status === 'active' && <i className="location-live-dot" />}
        </span>
        <span className="live-location-copy">
          <small>{eyebrow}</small>
          <b>{status === 'active' ? label : tx(label)}</b>
          <em>{detail}</em>
        </span>
        <span className="live-location-action">
          <RefreshCw size={14} className={isLoading ? 'is-spinning' : ''} />
          <span>{isError ? tx('Retry') : isLoading ? tx('Updating') : tx('Refresh')}</span>
        </span>
      </button>
    </section>
  );
}
