import { create } from 'zustand';
import { api, fetchNominatimReverse, formatReadableAddress, getCurrentCoordinates } from '../../services/api';
import type { SavedLocation } from '../types';

export type LiveLocationStatus = 'idle' | 'saved' | 'loading' | 'active' | 'denied' | 'unavailable' | 'timeout' | 'error';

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
  label: 'Set your location',
  detail: 'Tap to detect GPS or enter your address manually',
  updatedAt: null,
  refreshing: false,
};

export const useLiveLocationStore = create<LiveLocationState>(() => initialState);

export function formatCoordsLabel(latitude: number, longitude: number): string {
  const latDir = latitude >= 0 ? 'N' : 'S';
  const lonDir = longitude >= 0 ? 'E' : 'W';
  return `${Math.abs(latitude).toFixed(4)}° ${latDir}, ${Math.abs(longitude).toFixed(4)}° ${lonDir}`;
}

export function clearStoredLocation(): void {
  useLiveLocationStore.setState(initialState);
}

/** Hydrate location from the user's persisted PostgreSQL profile without requesting GPS. */
export function hydrateSavedLocation(saved: SavedLocation | null | undefined): void {
  if (!saved || (!saved.address && saved.latitude == null && saved.longitude == null)) {
    return;
  }
  const hasCoords = saved.latitude != null && saved.longitude != null;
  const label = saved.address || (hasCoords ? formatCoordsLabel(saved.latitude!, saved.longitude!) : 'Saved location');
  const updatedMs = saved.updated_at ? Date.parse(saved.updated_at) : null;
  useLiveLocationStore.setState({
    status: 'saved',
    coords: hasCoords ? { latitude: saved.latitude!, longitude: saved.longitude! } : null,
    label,
    detail: hasCoords ? formatCoordsLabel(saved.latitude!, saved.longitude!) : 'Saved to your account',
    updatedAt: updatedMs && Number.isFinite(updatedMs) ? updatedMs : null,
    refreshing: false,
  });
}

async function persistLocationToProfile(payload: { latitude: number | null; longitude: number | null; address: string }): Promise<SavedLocation> {
  return api<SavedLocation>('/profile/location', { method: 'PUT', body: payload });
}

/** Request a single GPS fix only on explicit user action, reverse-geocode, and persist if authenticated. */
export async function detectAndSaveCurrentLocation(options: { persist?: boolean; onSaved?: (saved: SavedLocation) => void } = {}): Promise<SavedLocation | null> {
  const { persist = false, onSaved } = options;
  const prev = useLiveLocationStore.getState();
  useLiveLocationStore.setState({
    status: prev.status === 'active' || prev.status === 'saved' ? prev.status : 'loading',
    label: prev.status === 'active' || prev.status === 'saved' ? prev.label : 'Detecting location…',
    detail: 'Requesting device GPS permission…',
    refreshing: true,
  });

  let coords: { latitude: number; longitude: number };
  try {
    coords = await getCurrentCoordinates({
      unavailable: 'Location access is unavailable on this device. Enter your address manually.',
      denied: 'Location permission denied. Allow access in settings or enter your address manually.',
      timeout: 'Location request timed out. Tap to retry or enter manually.',
      failed: 'Could not detect your GPS location. Tap to retry or enter manually.',
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Unable to retrieve your current location.';
    const lower = msg.toLowerCase();
    const status: LiveLocationStatus = lower.includes('denied')
      ? 'denied'
      : lower.includes('timed out')
        ? 'timeout'
        : lower.includes('unavailable')
          ? 'unavailable'
          : 'error';
    useLiveLocationStore.setState({
      status,
      label: status === 'denied' ? 'Location permission denied' : status === 'timeout' ? 'Location request timed out' : 'Location unavailable',
      detail: msg,
      refreshing: false,
    });
    return null;
  }

  let address = formatCoordsLabel(coords.latitude, coords.longitude);
  let geocoded = false;
  try {
    const reverse = await fetchNominatimReverse(coords.latitude, coords.longitude, { zoom: 17, timeoutMs: 6000 });
    address = formatReadableAddress(reverse);
    geocoded = true;
  } catch {
    geocoded = false;
  }

  const now = Date.now();
  useLiveLocationStore.setState({
    status: 'active',
    coords,
    label: address,
    detail: geocoded ? formatCoordsLabel(coords.latitude, coords.longitude) : 'GPS detected · address lookup unavailable (edit manually)',
    updatedAt: now,
    refreshing: false,
  });

  if (persist) {
    try {
      const saved = await persistLocationToProfile({
        latitude: coords.latitude,
        longitude: coords.longitude,
        address,
      });
      hydrateSavedLocation(saved);
      onSaved?.(saved);
      return saved;
    } catch {
      return { latitude: coords.latitude, longitude: coords.longitude, address };
    }
  }
  return { latitude: coords.latitude, longitude: coords.longitude, address };
}

/** Save a manually edited or selected location string (+ optional coordinates) to PostgreSQL. */
export async function saveManualLocation(
  address: string,
  coords: { latitude: number | null; longitude: number | null } | null,
  persist: boolean,
): Promise<SavedLocation> {
  const clean = address.trim();
  if (clean.length < 2) {
    throw new Error('Enter a valid location address (at least 2 characters).');
  }
  const payload = {
    address: clean,
    latitude: coords?.latitude ?? null,
    longitude: coords?.longitude ?? null,
  };
  if (persist) {
    const saved = await persistLocationToProfile(payload);
    hydrateSavedLocation(saved);
    return saved;
  }
  const local: SavedLocation = { ...payload, updated_at: new Date().toISOString() };
  hydrateSavedLocation(local);
  return local;
}

export function refreshLiveLocation(options: { persist?: boolean; onSaved?: (saved: SavedLocation) => void } = {}) {
  void detectAndSaveCurrentLocation(options);
}
