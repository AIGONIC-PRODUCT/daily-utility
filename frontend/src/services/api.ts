const envApiUrl = (import.meta.env.VITE_API_URL || '').trim();
export const API_URL = (envApiUrl || '/api').replace(/\/$/, '');
export const TOKEN_KEY = 'worker-connect.access-token';

export class ApiError extends Error {
  status: number;
  detail: string;
  path: string;

  constructor(message: string, status: number, path: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = message;
    this.path = path;
  }
}

export function isUnauthorizedError(cause: unknown): boolean {
  return cause instanceof ApiError && cause.status === 401;
}

type UnauthorizedListener = (info: { path: string; hadToken: boolean; detail: string }) => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

export function subscribeUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function normalizeToken(raw: string | null | undefined): string {
  const cleaned = (raw || '').trim();
  if (!cleaned || cleaned === 'null' || cleaned === 'undefined') return '';
  return cleaned;
}

export function getAccessToken(): string {
  if (typeof localStorage === 'undefined') return '';
  return normalizeToken(localStorage.getItem(TOKEN_KEY));
}

export function setAccessToken(token: string): void {
  if (typeof localStorage === 'undefined') return;
  const cleaned = normalizeToken(token);
  if (cleaned) localStorage.setItem(TOKEN_KEY, cleaned);
  else localStorage.removeItem(TOKEN_KEY);
}

type ApiOptions = { method?: string; body?: unknown; token?: string; headers?: HeadersInit; skipAuth?: boolean; signal?: AbortSignal };

export async function api<T>(path: string, { method = 'GET', body, token, headers = {}, skipAuth = false, signal }: ApiOptions = {}): Promise<T> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const accessToken = skipAuth ? '' : (normalizeToken(token) || getAccessToken());
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`${API_URL}${normalizedPath}`, {
      method,
      signal,
      credentials: skipAuth ? 'omit' : 'include',
      headers: {
        ...(!isForm && body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        ...headers,
      },
      ...(body !== undefined ? { body: isForm ? body as FormData : JSON.stringify(body) } : {}),
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') {
      throw cause;
    }
    throw new ApiError('Unable to connect to the server. Please try again.', 0, normalizedPath);
  }
  if (response.status === 204) return null as T;
  const contentType = response.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    const rawDetail = typeof data === 'object' && data ? (data as { detail?: unknown; message?: unknown }).detail ?? (data as { message?: unknown }).message : data;
    const rawMessage = Array.isArray(rawDetail)
      ? rawDetail
        .map((item) => (typeof item === 'object' && item && 'msg' in item ? String((item as { msg: unknown }).msg) : ''))
        .filter(Boolean)
        .join('; ')
      : rawDetail;
    const message = typeof rawMessage === 'string' && rawMessage.trim() ? rawMessage : `Request failed (${response.status})`;
    if (
      !skipAuth
      && response.status === 401
      && !/^\/auth\/(login|admin\/login|register|otp|me)/.test(normalizedPath)
    ) {
      unauthorizedListeners.forEach((listener) => listener({ path: normalizedPath, hadToken: Boolean(accessToken), detail: message }));
    }
    throw new ApiError(message, response.status, normalizedPath);
  }
  return data as T;
}

export async function download(path: string, filename: string): Promise<void> {
  const accessToken = getAccessToken();
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      credentials: 'include',
      headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
    });
  } catch {
    throw new ApiError('Unable to connect to the server. Please try again.', 0, path);
  }
  if (!response.ok) throw new ApiError(`Download failed (${response.status})`, response.status, path);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

type GeolocationMessages = { unavailable?: string; denied?: string; timeout?: string; failed?: string };

/** Request a single GPS fix only when explicitly initiated by the user. */
export function getCurrentCoordinates(messages: GeolocationMessages = {}): Promise<{ latitude: number; longitude: number }> {
  if (!navigator.geolocation) {
    return Promise.reject(new Error(messages.unavailable || 'Location access is not available in this browser.'));
  }
  return new Promise((resolve, reject) => {
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => resolve({ latitude: Number(coords.latitude.toFixed(7)), longitude: Number(coords.longitude.toFixed(7)) }),
      (cause) => reject(new Error(
        cause.code === cause.PERMISSION_DENIED
          ? (messages.denied || 'Location permission was denied. Allow it in your browser settings or enter it manually.')
          : cause.code === cause.TIMEOUT
            ? (messages.timeout || 'Could not get your location in time. Try again or enter it manually.')
            : (messages.failed || 'Could not get your location. Enter it manually or try again.'),
      )),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 },
    );
  });
}

export type NominatimReverseResult = {
  display_name?: string;
  error?: string;
  address?: Record<string, string | undefined>;
};

export async function fetchNominatimReverse(
  latitude: number,
  longitude: number,
  { zoom = 18, timeoutMs = 7000, signal }: { zoom?: number; timeoutMs?: number; signal?: AbortSignal } = {},
): Promise<NominatimReverseResult> {
  if (typeof fetch !== 'function') {
    throw new Error('Address lookup is unavailable in this environment.');
  }
  const controller = new AbortController();
  const forwardAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener('abort', forwardAbort, { once: true });
  }
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const url = `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${encodeURIComponent(latitude)}&lon=${encodeURIComponent(longitude)}&zoom=${zoom}&addressdetails=1`;
    const response = await fetch(url, {
      signal: controller.signal,
      headers: { Accept: 'application/json' },
    });
    if (!response.ok) {
      throw new Error(`Address lookup failed (${response.status}).`);
    }
    const data = (await response.json()) as NominatimReverseResult;
    if (data?.error) {
      throw new Error(data.error);
    }
    return data || {};
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener('abort', forwardAbort);
  }
}

export function formatReadableAddress(data: NominatimReverseResult): string {
  const addr = data.address || {};
  const street = [addr.house_number, addr.road || addr.pedestrian || addr.residential || addr.footway]
    .filter((v): v is string => Boolean(v && v.trim()))
    .join(' ');
  const locality = addr.neighbourhood || addr.suburb || addr.quarter || addr.village || addr.hamlet || '';
  const city = addr.city || addr.town || addr.municipality || '';
  const district = addr.state_district || addr.county || '';
  const state = addr.state || '';
  const postcode = (addr.postcode || '').trim();

  const rawParts = [street, locality, city, district, state].map((p) => p.trim()).filter(Boolean);
  const seen = new Set<string>();
  const uniqueParts: string[] = [];
  for (const part of rawParts) {
    const key = part.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      uniqueParts.push(part);
    }
  }
  let formatted = uniqueParts.join(', ');
  if (postcode && !formatted.toLowerCase().includes(postcode.toLowerCase())) {
    formatted = formatted ? `${formatted} ${postcode}` : postcode;
  }
  if (formatted.length >= 4) return formatted;
  const fallback = (data.display_name || '')
    .split(',')
    .map((part) => part.trim())
    .filter(Boolean)
    .slice(0, 5)
    .join(', ');
  if (fallback.length >= 4) return fallback;
  throw new Error('Could not retrieve a readable street address for this location.');
}

/** Reverse-geocode coordinates into a readable postal/service address. */
export async function reverseGeocodeAddress(latitude: number, longitude: number): Promise<string> {
  const data = await fetchNominatimReverse(latitude, longitude, { zoom: 18, timeoutMs: 7000 });
  return formatReadableAddress(data);
}

/** Build a ws/wss URL anchored at API_URL, appending a token query parameter when given. */
export function buildApiWebSocketUrl(path: string, token?: string | null): URL {
  const apiUrl = new URL(API_URL, window.location.origin);
  const cleanBase = apiUrl.pathname.replace(/\/$/, '');
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  const socketUrl = new URL(`${cleanBase}${cleanPath}`, apiUrl);
  socketUrl.protocol = apiUrl.protocol === 'https:' ? 'wss:' : 'ws:';
  if (token) {
    socketUrl.searchParams.set('token', token);
  }
  return socketUrl;
}

export interface ResilientSocketOptions {
  url: string | URL;
  onMessage: (event: MessageEvent<string>) => void;
  onOpen?: () => void;
  onFallback?: () => void;
  maxHandshakeFailures?: number;
  baseDelayMs?: number;
}

/**
 * Connect a WebSocket with bounded retries that yields cleanly when serverless
 * hosts reject upgrades before the socket opens.
 */
export function connectResilientSocket(options: ResilientSocketOptions): () => void {
  const maxFailures = options.maxHandshakeFailures ?? 2;
  const baseDelayMs = options.baseDelayMs ?? 2000;
  let socket: WebSocket | undefined;
  let retryTimer = 0;
  let stopped = false;
  let openedOnce = false;
  let fallbackFired = false;
  let consecutiveFailures = 0;

  const connect = () => {
    if (stopped) return;
    let openedThisAttempt = false;
    try {
      socket = new WebSocket(options.url);
    } catch {
      if (!fallbackFired) {
        fallbackFired = true;
        options.onFallback?.();
      }
      return;
    }

    socket.onopen = () => {
      openedThisAttempt = true;
      openedOnce = true;
      fallbackFired = false;
      consecutiveFailures = 0;
      options.onOpen?.();
    };
    socket.onmessage = (event) => {
      if (typeof event.data === 'string') {
        options.onMessage(event as MessageEvent<string>);
      }
    };
    socket.onclose = () => {
      if (stopped) return;
      consecutiveFailures = openedThisAttempt ? 0 : consecutiveFailures + 1;
      if (consecutiveFailures >= maxFailures) {
        if (!fallbackFired) {
          fallbackFired = true;
          options.onFallback?.();
        }
        if (!openedOnce) {
          return;
        }
      }
      const delay = openedThisAttempt
        ? baseDelayMs
        : Math.min(baseDelayMs * Math.max(1, consecutiveFailures), 15000);
      retryTimer = window.setTimeout(connect, delay);
    };
  };

  connect();
  return () => {
    stopped = true;
    window.clearTimeout(retryTimer);
    socket?.close();
  };
}
