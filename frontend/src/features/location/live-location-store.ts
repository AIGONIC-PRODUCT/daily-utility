import { create } from 'zustand';
import { fetchNominatimReverse } from '../../services/api';

export type LiveLocationStatus = 'idle' | 'loading' | 'active' | 'denied' | 'unavailable' | 'timeout' | 'error';

export type LiveLocationCoords = {
  latitude: number;
  longitude: number;
  accuracy?: number;
};

type LiveLocationState = {
  status: LiveLocationStatus;
  coords: LiveLocationCoords | null;
  label: string;
  detail: string;
  updatedAt: number | null;
  refreshing: boolean;
};

const initialState: LiveLocationState = {
  status: 'idle',
  coords: null,
  label: 'Detecting live location…',
  detail: 'Waiting for browser GPS permission',
  updatedAt: null,
  refreshing: false,
};

export const useLiveLocationStore = create<LiveLocationState>(() => initialState);

let watchId: number | null = null;
let subscriberCount = 0;
let lastGeocoded: { latitude: number; longitude: number } | null = null;
let activeGeocodeAbort: AbortController | null = null;

function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const rad = Math.PI / 180;
  const dLat = (lat2 - lat1) * rad;
  const dLon = (lon2 - lon1) * rad;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
  return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

export function formatCoordsLabel(latitude: number, longitude: number): string {
  const latDir = latitude >= 0 ? 'N' : 'S';
  const lonDir = longitude >= 0 ? 'E' : 'W';
  return `${Math.abs(latitude).toFixed(4)}° ${latDir}, ${Math.abs(longitude).toFixed(4)}° ${lonDir}`;
}

async function reverseGeocode(latitude: number, longitude: number): Promise<string | null> {
  activeGeocodeAbort?.abort();
  const controller = new AbortController();
  activeGeocodeAbort = controller;
  try {
    const data = await fetchNominatimReverse(latitude, longitude, { zoom: 16, timeoutMs: 5000, signal: controller.signal });
    const addr = data.address || {};
    const locality = addr.neighbourhood || addr.suburb || addr.quarter || addr.village || addr.town;
    const city = addr.city || addr.state_district || addr.county;
    const state = addr.state;
    const parts = [locality, city, state].filter((part): part is string => Boolean(part && part.trim()));
    const deduped = parts.filter((part, idx) => parts.indexOf(part) === idx);
    if (deduped.length > 0) return deduped.slice(0, 3).join(', ');
    if (data.display_name) {
      return data.display_name
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
        .slice(0, 3)
        .join(', ');
    }
    return null;
  } catch {
    return null;
  } finally {
    if (activeGeocodeAbort === controller) activeGeocodeAbort = null;
  }
}

async function applyPosition(position: GeolocationPosition, forceGeocode = false) {
  const latitude = Number(position.coords.latitude.toFixed(6));
  const longitude = Number(position.coords.longitude.toFixed(6));
  const accuracy = Number.isFinite(position.coords.accuracy) ? Math.round(position.coords.accuracy) : undefined;
  const fallbackLabel = formatCoordsLabel(latitude, longitude);
  const accuracyDetail = accuracy ? `Live GPS active · ±${accuracy} m` : 'Live GPS tracking active';
  const current = useLiveLocationStore.getState();

  const movedEnough =
    forceGeocode ||
    !lastGeocoded ||
    haversineKm(lastGeocoded.latitude, lastGeocoded.longitude, latitude, longitude) > 0.15;

  useLiveLocationStore.setState({
    status: 'active',
    coords: { latitude, longitude, accuracy },
    label: current.status === 'active' && current.label ? current.label : fallbackLabel,
    detail: accuracyDetail,
    updatedAt: Date.now(),
    refreshing: false,
  });

  if (movedEnough) {
    lastGeocoded = { latitude, longitude };
    const placeName = await reverseGeocode(latitude, longitude);
    const latest = useLiveLocationStore.getState();
    if (latest.status === 'active') {
      useLiveLocationStore.setState({
        label: placeName || fallbackLabel,
        detail: placeName ? `${fallbackLabel} · ${accuracyDetail}` : accuracyDetail,
      });
    }
  }
}

function applyGeolocationError(err: GeolocationPositionError) {
  let status: LiveLocationStatus = 'error';
  let label = 'Location unavailable';
  let detail = err.message || 'Unable to retrieve your current location.';

  if (err.code === err.PERMISSION_DENIED) {
    status = 'denied';
    label = 'Location permission denied';
    detail = 'Allow location access in browser settings, then retry.';
  } else if (err.code === err.POSITION_UNAVAILABLE) {
    status = 'unavailable';
    label = 'GPS signal unavailable';
    detail = 'Location signal could not be found. Tap to retry.';
  } else if (err.code === err.TIMEOUT) {
    status = 'timeout';
    label = 'Location request timed out';
    detail = 'GPS lock took too long. Tap to retry.';
  }

  useLiveLocationStore.setState({
    status,
    label,
    detail,
    refreshing: false,
  });
}

function attachWatcher() {
  if (typeof navigator === 'undefined' || !navigator.geolocation) {
    useLiveLocationStore.setState({
      status: 'unavailable',
      label: 'Geolocation unavailable',
      detail: 'This browser does not support live GPS tracking.',
      refreshing: false,
    });
    return;
  }

  const current = useLiveLocationStore.getState();
  if (current.status === 'idle') {
    useLiveLocationStore.setState({
      status: 'loading',
      label: 'Detecting live location…',
      detail: 'Requesting GPS location',
      refreshing: true,
    });
  }

  if (watchId === null) {
    watchId = navigator.geolocation.watchPosition(
      (pos) => {
        void applyPosition(pos, false);
      },
      (err) => {
        applyGeolocationError(err);
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 10000 },
    );
  }
}

export function refreshLiveLocation() {
  if (typeof navigator === 'undefined' || !navigator.geolocation) {
    useLiveLocationStore.setState({
      status: 'unavailable',
      label: 'Geolocation unavailable',
      detail: 'This browser does not support live GPS tracking.',
      refreshing: false,
    });
    return;
  }

  const prev = useLiveLocationStore.getState();
  useLiveLocationStore.setState({
    status: prev.status === 'active' ? 'active' : 'loading',
    label: prev.status === 'active' ? prev.label : 'Detecting live location…',
    detail: 'Updating current GPS location…',
    refreshing: true,
  });

  if (watchId !== null) {
    navigator.geolocation.clearWatch(watchId);
    watchId = null;
  }
  attachWatcher();

  navigator.geolocation.getCurrentPosition(
    (pos) => {
      void applyPosition(pos, true);
    },
    (err) => {
      applyGeolocationError(err);
    },
    { enableHighAccuracy: true, timeout: 12000, maximumAge: 0 },
  );
}

export function startLiveLocationTracking(): () => void {
  subscriberCount += 1;
  if (subscriberCount === 1) {
    attachWatcher();
  }
  return () => {
    subscriberCount = Math.max(0, subscriberCount - 1);
    if (subscriberCount === 0 && watchId !== null && typeof navigator !== 'undefined' && navigator.geolocation) {
      navigator.geolocation.clearWatch(watchId);
      watchId = null;
    }
  };
}
