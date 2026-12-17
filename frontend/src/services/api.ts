export const API_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000/api').replace(/\/$/, '');
const TOKEN_KEY = 'worker-connect.access-token';

export function getAccessToken(): string {
  return typeof localStorage === 'undefined' ? '' : localStorage.getItem(TOKEN_KEY) || '';
}

export function setAccessToken(token: string): void {
  if (typeof localStorage === 'undefined') return;
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

type ApiOptions = { method?: string; body?: unknown; token?: string; headers?: HeadersInit };

export async function api<T>(path: string, { method = 'GET', body, token, headers = {} }: ApiOptions = {}): Promise<T> {
  const accessToken = token ?? getAccessToken();
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
  const response = await fetch(`${API_URL}${path.startsWith('/') ? path : `/${path}`}`, {
    method,
    headers: {
      ...(!isForm && body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      ...headers,
    },
    ...(body !== undefined ? { body: isForm ? body as FormData : JSON.stringify(body) } : {}),
  });
  if (response.status === 204) return null as T;
  const contentType = response.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    const message = typeof data === 'object' && data ? (data as { detail?: string; message?: string }).detail || (data as { message?: string }).message : data;
    throw new Error(typeof message === 'string' ? message : `Request failed (${response.status})`);
  }
  return data as T;
}

export async function download(path: string, filename: string): Promise<void> {
  const response = await fetch(`${API_URL}${path}`, { headers: getAccessToken() ? { Authorization: `Bearer ${getAccessToken()}` } : {} });
  if (!response.ok) throw new Error(`Download failed (${response.status})`);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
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
