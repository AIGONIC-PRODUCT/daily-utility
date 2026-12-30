import http from 'k6/http';
import { check, group, sleep } from 'k6';
import { Rate } from 'k6/metrics';

const BASE_URL = (__ENV.BASE_URL || 'http://localhost:8001').replace(/\/$/, '');
const AUTH_TOKEN = __ENV.AUTH_TOKEN || '';
const PROFILE = String(__ENV.PROFILE || '100');

const errorRate = new Rate('errors');

const STAGES_BY_PROFILE = {
  '100': [
    { duration: '30s', target: 50 },
    { duration: '1m', target: 100 },
    { duration: '20s', target: 0 },
  ],
  '500': [
    { duration: '45s', target: 100 },
    { duration: '1m', target: 300 },
    { duration: '1m', target: 500 },
    { duration: '30s', target: 0 },
  ],
  '1000': [
    { duration: '1m', target: 250 },
    { duration: '1m', target: 600 },
    { duration: '1m', target: 1000 },
    { duration: '45s', target: 0 },
  ],
};

export const options = {
  stages: STAGES_BY_PROFILE[PROFILE] || STAGES_BY_PROFILE['100'],
  thresholds: {
    http_req_failed: ['rate<0.02'],
    http_req_duration: ['p(95)<1000'],
    errors: ['rate<0.02'],
  },
};

export default function () {
  group('health_and_catalog', () => {
    const h = http.get(`${BASE_URL}/api/health?shallow=true`);
    const okH = check(h, { 'health 200': (r) => r.status === 200 });
    errorRate.add(!okH);

    const cat = http.get(`${BASE_URL}/api/categories`);
    const okCat = check(cat, { 'categories 200': (r) => r.status === 200 });
    errorRate.add(!okCat);

    const svc = http.get(`${BASE_URL}/api/services`);
    const okSvc = check(svc, { 'services 200': (r) => r.status === 200 });
    errorRate.add(!okSvc);

    const wk = http.get(`${BASE_URL}/api/workers/discover`);
    const okWk = check(wk, { 'workers discover 200': (r) => r.status === 200 });
    errorRate.add(!okWk);
  });

  if (AUTH_TOKEN) {
    group('authenticated_reads', () => {
      const headers = { Authorization: `Bearer ${AUTH_TOKEN}` };
      const me = http.get(`${BASE_URL}/api/auth/me`, { headers });
      const okMe = check(me, { 'auth/me 200': (r) => r.status === 200 });
      errorRate.add(!okMe);

      const bk = http.get(`${BASE_URL}/api/bookings`, { headers });
      const okBk = check(bk, { 'bookings 200': (r) => r.status === 200 });
      errorRate.add(!okBk);
    });
  }

  sleep(0.5);
}
