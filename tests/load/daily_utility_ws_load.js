import ws from 'k6/ws';
import { check } from 'k6';

const WS_URL = __ENV.WS_URL || 'ws://localhost:8002/api/bookings/REPLACE_BOOKING_ID/ws';
const AUTH_TOKEN = __ENV.AUTH_TOKEN || '';

export const options = {
  vus: Number(__ENV.VUS || 50),
  duration: __ENV.DURATION || '30s',
};

export default function () {
  const url = AUTH_TOKEN ? `${WS_URL}?token=${encodeURIComponent(AUTH_TOKEN)}` : WS_URL;
  const res = ws.connect(url, {}, (socket) => {
    socket.on('open', () => {
      socket.setTimeout(() => socket.close(), 5000);
    });
    socket.on('error', () => {
      socket.close();
    });
  });
  check(res, { 'ws handshake attempted': (r) => r && [101, 401, 403, 404].includes(r.status) });
}
