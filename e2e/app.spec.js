import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

async function mockCustomerSession(page) {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem('__pw_seeded_auth')) {
      localStorage.setItem('worker-connect.access-token', 'test-token');
      sessionStorage.setItem('__pw_seeded_auth', '1');
    }
  });
  await page.route('**/api/auth/me', async (route) => route.fulfill({ json: {
    id: 'customer-1',
    name: 'Test Customer',
    role: 'customer',
    email: 'customer@example.test',
    mobile: '+919876543210',
  } }));
}

test.beforeEach(async ({ page }) => {
  await page.route('**/api/services', async (route) => route.fulfill({ json: [
    { id: 1, name: 'Deep Home Cleaning', category: 'Housekeeping', worker_category: 'Housekeeping', description: 'A careful clean for the whole home.', base_price: 49, duration: '2–3 hrs', rating: 4.9, review_count: 312 },
    { id: 2, name: 'Pipe & Faucet Fix', category: 'Plumbing', worker_category: 'Plumbing', description: 'Leak checks and faucet repairs.', base_price: 39, duration: '1–2 hrs', rating: 4.8, review_count: 186 },
  ] }));
  await page.route('**/api/auth/me', async (route) => route.fulfill({ status: 401, json: { detail: 'Not signed in' } }));
  await page.route('**/api/agent/sessions**', async (route) => route.fulfill({ json: { sessions: [] } }));
  await page.route('**/api/categories', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/notifications', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/addresses', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/profile/location', async (route) => route.fulfill({ json: { latitude: 11.0168, longitude: 76.9558, address: 'Coimbatore' } }));
  await page.route('**/api/profile/worker-location', async (route) => route.fulfill({ json: { latitude: null, longitude: null } }));
  await page.route('**/api/agency/workers', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/bookings/*/review', async (route) => route.fulfill({ json: null }));
  await page.route('**/api/bookings/*/messages', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/bookings/*/messages/read', async (route) => route.fulfill({ json: { unread_count: 0 } }));
  await page.route('**/api/worker/payouts**', async (route) => route.fulfill({ json: { summary: null, payouts: [] } }));
  await page.route('**/api/worker/dashboard', async (route) => route.fulfill({ json: {
    jobs: [],
    is_available: false,
    verification_status: 'Approved',
    earnings_completed: 0,
  } }));
  await page.route('**/api/agency/dashboard', async (route) => route.fulfill({ json: {
    workers_total: 0,
    workers_pending: 0,
    bookings_total: 0,
    bookings_pending: 0,
    completed_total: 0,
    revenue_paid: 0,
  } }));
});

test('home and services adapt at mobile, tablet and desktop widths', async ({ page }) => {
  await mockCustomerSession(page);
  await page.context().grantPermissions(['geolocation']);
  await page.context().setGeolocation({ latitude: 11.0168, longitude: 76.9558 });
  for (const width of [360, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/');
    await expect(page.getByRole('heading', { name: /Good morning/ })).toHaveCount(0);
    await expect(page.locator('.hero-card')).toHaveCount(0);
    await expect(page.locator('.live-location-bar')).toBeVisible();
    const searchTop = await page.locator('.home-search').evaluate((element) => element.getBoundingClientRect().top);
    const locationTop = await page.locator('.live-location-bar').evaluate((element) => element.getBoundingClientRect().top);
    expect(searchTop).toBeLessThan(locationTop);
    await expect(page.getByRole('heading', { name: 'Local provider samples' })).toHaveCount(0);
    const dimensions = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth }));
    expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport + 1);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator('.live-location-bar').click();
  await expect(page).toHaveURL(/\/$/);
  await page.locator('.bottom-nav').getByRole('link', { name: /Services/ }).click();
  await expect(page).toHaveURL(/\/services$/);
  await expect(page.getByLabel('Search all services')).toBeVisible();
  await expect(page.locator('.filter-row')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Pipe & Faucet Fix/ })).toBeVisible();
});

test('desktop service cards respond to pointer movement', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === 'mobile-chromium', 'Pointer tilt is only enabled for fine pointers.');
  await mockCustomerSession(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/services');
  const card = page.locator('.service-card').first();
  await card.scrollIntoViewIfNeeded();
  const bounds = await card.boundingBox();
  expect(bounds).not.toBeNull();
  await page.mouse.move(bounds.x + bounds.width * 0.75, bounds.y + bounds.height * 0.35);
  await expect.poll(() => card.evaluate((element) => element.style.getPropertyValue('--tilt-x'))).not.toBe('');
  const helpButton = page.locator('.support-fab');
  const helpBounds = await helpButton.boundingBox();
  expect(helpBounds).not.toBeNull();
  await page.mouse.move(helpBounds.x + helpBounds.width * 0.75, helpBounds.y + helpBounds.height * 0.35);
  await expect.poll(() => helpButton.evaluate((element) => getComputedStyle(element).transform)).not.toBe('none');
});

test('local provider samples section is removed across home and services', async ({ page }) => {
  await mockCustomerSession(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  for (const route of ['/', '/services']) {
    await page.goto(route);
    await expect(page.getByRole('heading', { name: 'Local provider samples' })).toHaveCount(0);
    await expect(page.getByText(/not verified or bookable/)).toHaveCount(0);
    await expect(page.locator('.provider-directory')).toHaveCount(0);
  }
});

test('service detail opens an accessible booking sheet', async ({ page }) => {
  await mockCustomerSession(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/service/1');
  await page.getByRole('button', { name: /Book this service/ }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByLabel('Preferred date and time')).toBeVisible();
  await expect(page.getByLabel('Service address')).toBeVisible();
});

test('customers can review a completed booking and book the service again', async ({ page }) => {
  let savedReview = null;
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'test-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: {
    id: 'customer-1',
    name: 'Test Customer',
    role: 'customer',
    email: 'customer@example.test',
  } }));
  await page.route('**/api/bookings/booking-review-1', (route) => route.fulfill({ json: {
    id: 'booking-review-1',
    code: 'WC-TEST-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Test Worker',
    service_id: 1,
    service: 'Deep Home Cleaning',
    category: 'Housekeeping',
    status: 'completed',
    date: new Date().toISOString(),
    address: '42 Test Street',
    amount: 49,
    events: [],
  } }));
  await page.route('**/api/invoices/booking-review-1', (route) => route.fulfill({ json: {
    invoice_number: 'INV-TEST-1',
    total_amount: 49,
    payment_status: 'unpaid',
  } }));
  await page.route('**/api/bookings/booking-review-1/review', async (route) => {
    if (route.request().method() === 'POST') {
      savedReview = route.request().postDataJSON();
      await route.fulfill({ json: { ...savedReview, id: 'review-1', booking_id: 'WC-TEST-1' } });
      return;
    }
    await route.fulfill({ json: savedReview });
  });
  await page.goto('/booking/booking-review-1');
  await expect(page.getByRole('heading', { name: 'Rate your experience' })).toBeVisible();
  await page.getByLabel('Rating').selectOption('4');
  await page.getByLabel('Review (optional)').fill('On time and careful.');
  await page.getByRole('button', { name: 'Submit review' }).click();
  await expect(page.getByRole('heading', { name: 'Your review' })).toBeVisible();
  await expect(page.getByText('On time and careful.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Book this service again' })).toBeVisible();
  expect(savedReview).toEqual({ rating: 4, comment: 'On time and careful.' });
  await page.getByRole('button', { name: 'Book this service again' }).click();
  await expect(page).toHaveURL(/\/service\/1$/);
  await expect(page.getByRole('heading', { name: 'Deep Home Cleaning' })).toBeVisible();
});

test('worker can request itemized extra charges from the active job status page', async ({ page }) => {
  let booking = {
    id: 'booking-charge-1',
    code: 'WC-CHARGE-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Test Worker',
    service_id: 2,
    service: 'Pipe & Faucet Fix',
    category: 'Plumbing',
    status: 'in_progress',
    date: new Date().toISOString(),
    address: '42 Test Street',
    amount: 39,
    events: [],
    charges: [],
  };
  let chargePayload;
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'test-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: {
    id: 'worker-1',
    name: 'Test Worker',
    role: 'worker',
    email: 'worker@example.test',
  } }));
  await page.route('**/api/bookings/booking-charge-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/bookings/booking-charge-1/charges', async (route) => {
    chargePayload = route.request().postDataJSON();
    booking.charges = [{
      id: 'charge-1',
      description: chargePayload.description,
      items: chargePayload.items,
      labour_amount: chargePayload.labour_amount,
      requested_amount: 275,
      status: 'pending',
      decision_note: null,
    }];
    await route.fulfill({ status: 201, json: booking.charges[0] });
  });
  await page.goto('/booking/booking-charge-1');
  await expect(page.getByRole('heading', { name: 'Request additional charges' })).toBeVisible();
  await page.getByLabel('Description of additional work').fill('Replace damaged pipe section');
  await page.getByLabel('Material 1').fill('Pipe section');
  await page.getByLabel('Unit price (₹)').fill('100');
  await page.getByLabel('Quantity').fill('2');
  await page.getByLabel('Additional labour (₹)').fill('75');
  await page.getByRole('button', { name: 'Send for customer approval' }).click();
  await expect(page.getByRole('heading', { name: 'Additional charges', exact: true })).toBeVisible();
  await expect(page.getByText('₹275')).toBeVisible();
  expect(chargePayload).toMatchObject({
    description: 'Replace damaged pipe section',
    items: [{ name: 'Pipe section', quantity: 2, unit_price: 100 }],
    labour_amount: 75,
  });
});

test('customers can reschedule or cancel eligible bookings with a visible zero fee', async ({ page }) => {
  let booking = {
    id: 'booking-change-1',
    code: 'WC-CHANGE-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Test Worker',
    service_id: 1,
    service: 'Deep Home Cleaning',
    category: 'Housekeeping',
    status: 'assigned',
    date: new Date(Date.now() + 86400000).toISOString(),
    address: '42 Test Street',
    amount: 49,
    events: [],
    charges: [],
  };
  let reschedulePayload;
  let cancelPayload;
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'test-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: {
    id: 'customer-1',
    name: 'Test Customer',
    role: 'customer',
    email: 'customer@example.test',
  } }));
  await page.route('**/api/bookings/booking-change-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/bookings/booking-change-1/reschedule', async (route) => {
    reschedulePayload = route.request().postDataJSON();
    booking = { ...booking, status: 'pending', worker_id: null, worker: null, date: reschedulePayload.scheduled_at };
    await route.fulfill({ json: { booking, reschedule_fee_amount: 0, currency: 'INR' } });
  });
  await page.route('**/api/bookings/booking-change-1/customer-cancel', async (route) => {
    cancelPayload = route.request().postDataJSON();
    booking = { ...booking, status: 'cancelled' };
    await route.fulfill({ json: { booking, cancellation_fee_amount: 0, currency: 'INR' } });
  });
  await page.goto('/booking/booking-change-1');
  await expect(page.getByRole('heading', { name: 'Change or cancel booking' })).toBeVisible();
  await expect(page.getByText('Rescheduling fee: ₹0')).toBeVisible();
  await expect(page.getByText('Cancellation fee: ₹0')).toBeVisible();
  const future = new Date(Date.now() + 3 * 86400000);
  const localDate = new Date(future.getTime() - future.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  await page.getByLabel('New date and time').fill(localDate);
  await page.getByLabel('Reason for rescheduling').fill('Need a later appointment');
  await page.getByRole('button', { name: 'Confirm new time' }).click();
  await expect(page.getByText('Booking rescheduled. Rescheduling fee: ₹0.')).toBeVisible();
  expect(reschedulePayload.reason).toBe('Need a later appointment');
  expect(new Date(reschedulePayload.scheduled_at).getTime()).toBeGreaterThan(Date.now());
  await page.getByLabel('Reason for cancellation').fill('Plans changed');
  await page.getByRole('button', { name: 'Confirm cancellation' }).click();
  await expect(page.locator('.status-cancelled')).toBeVisible();
  expect(cancelPayload).toEqual({ reason: 'Plans changed' });
});

test('customer can share booking summary with the current worker and arrival status', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('worker-connect.access-token', 'test-token');
    window.__sharedBooking = null;
    Object.defineProperty(navigator, 'share', { configurable: true, value: async (payload) => { window.__sharedBooking = payload; } });
  });
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: {
    id: 'customer-1',
    name: 'Test Customer',
    role: 'customer',
    email: 'customer@example.test',
  } }));
  await page.route('**/api/bookings/booking-share-1', (route) => route.fulfill({ json: {
    id: 'booking-share-1',
    code: 'WC-SHARE-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Ravi Kumar',
    service_id: 1,
    service: 'Deep Home Cleaning',
    category: 'Housekeeping',
    status: 'on_the_way',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    amount: 49,
    events: [],
    charges: [],
  } }));
  await page.route('**/api/bookings/booking-share-1/share-link', (route) => route.fulfill({ json: {
    active: true,
    share_token: 'share-tok-1',
    share_path: '/track/share-tok-1',
    deep_link: 'dailyutility://track/share-tok-1',
    booking_code: 'WC-SHARE-1',
    expires_at: '2027-01-22T10:30:00Z',
  } }));
  await page.goto('/booking/booking-share-1');
  await page.getByRole('button', { name: 'Share Booking' }).click();
  await expect.poll(() => page.evaluate(() => window.__sharedBooking)).not.toBeNull();
  const share = await page.evaluate(() => window.__sharedBooking);
  expect(share.title).toBe('Track my Daily Utility booking');
  expect(share.text).toContain('WC-SHARE-1');
  expect(share.text).toContain('/track/share-tok-1');
  expect(share.text).not.toContain('42 Test Street, Coimbatore');
  await expect(page.getByRole('button', { name: 'Copy Link' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Regenerate Link' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Revoke Link' })).toBeVisible();
});

test('worker earnings CSV includes only paid completed work for the selected period', async ({ page }) => {
  const date = new Date().toISOString();
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'test-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: {
    id: 'worker-1',
    name: 'Test Worker',
    role: 'worker',
    email: 'worker@example.test',
  } }));
  await page.route('**/api/worker/dashboard', (route) => route.fulfill({ json: {
    is_available: true,
    verification_status: 'Approved',
    earnings_completed: 125,
    average_rating: 5,
    review_count: 1,
    jobs: [
      { id: 'paid-job', code: 'WC-PAID-1', service: 'Pipe repair', status: 'completed', payment_status: 'paid', date, amount: 125 },
      { id: 'unpaid-job', code: 'WC-UNPAID-1', service: 'Cleaning', status: 'completed', payment_status: 'unpaid', date, amount: 200 },
    ],
  } }));
  await page.goto('/payments');
  const report = page.locator('.worker-earnings-report');
  await expect(report.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-pressed', 'true');
  await expect(report).toContainText('₹125');
  await expect(report).toContainText('1 paid jobs');
  const todayDownloadPromise = page.waitForEvent('download');
  await report.getByRole('button', { name: 'Download CSV' }).click();
  const todayDownload = await todayDownloadPromise;
  expect(todayDownload.suggestedFilename()).toContain('today-earnings');
  await report.getByRole('button', { name: 'This Week' }).click();
  await expect(report.getByRole('button', { name: 'This Week' })).toHaveAttribute('aria-pressed', 'true');
  const weekDownloadPromise = page.waitForEvent('download');
  await report.getByRole('button', { name: 'Download CSV' }).click();
  const weekDownload = await weekDownloadPromise;
  expect(weekDownload.suggestedFilename()).toContain('week-earnings');
  await report.getByRole('button', { name: 'This Month' }).click();
  await expect(report.getByRole('button', { name: 'This Month' })).toHaveAttribute('aria-pressed', 'true');
});

test('back button returns from a directly opened service to the catalogue', async ({ page }) => {
  await mockCustomerSession(page);
  await page.goto('/service/1');
  await page.getByRole('button', { name: 'Go back' }).click();
  await expect(page).toHaveURL(/\/services$/);
  await expect(page.getByLabel('Search all services')).toBeVisible();
});

test('AI service search ranks matching catalogue services', async ({ page }) => {
  await mockCustomerSession(page);
  let searchedUrl = '';
  await page.route('**/api/services?q=*', async (route) => {
    searchedUrl = route.request().url();
    await route.fulfill({ json: [
      { id: 2, name: 'Pipe & Faucet Fix', category: 'Plumbing', worker_category: 'Plumbing', description: 'Leak checks and faucet repairs.', base_price: 39, duration: '1–2 hrs', rating: 4.8, review_count: 186 },
    ] });
  });
  await page.goto('/services');
  await page.getByLabel('Search all services').fill('fix leaking kitchen tap');
  await page.getByRole('button', { name: 'Search with AI' }).click();
  await expect(page.getByText('Matching services from the current catalogue.')).toBeVisible();
  expect(searchedUrl).toContain('q=fix%20leaking%20kitchen%20tap');
  await expect(page.getByRole('button', { name: /Pipe & Faucet Fix/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /Deep Home Cleaning/ })).toHaveCount(0);
});

test('settings language selection applies Tamil and persists across reloads', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'test-token'));
  await page.route('**/api/auth/me', async (route) => route.fulfill({ json: {
    id: 'customer-1',
    name: 'Test Customer',
    role: 'customer',
    email: 'customer@example.test',
  } }));
  await page.goto('/settings');
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await page.locator('.segmented').nth(1).getByRole('button', { name: 'Tamil', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'அமைப்புகள்' })).toBeVisible();
  await expect(page.getByText('தோற்றம்')).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'அமைப்புகள்' })).toBeVisible();
  await page.goto('/services');
  await expect(page.getByPlaceholder('குழாய், சுத்தம் போன்றவற்றை தேடுங்கள்...')).toBeVisible();
  await expect(page.locator('.filter-row')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /ஆழமான வீட்டு சுத்தம்/ })).toBeVisible();
});

test('header and login language toggle defaults to English and supports Tamil and Hindi', async ({ page }) => {
  await page.goto('/login');
  const langSelect = page.getByLabel('Language');
  await expect(langSelect).toHaveValue('en');
  await expect(page.getByRole('heading', { name: 'Sign in with OTP' })).toBeVisible();

  await langSelect.selectOption('ta');
  await expect(page.getByRole('heading', { name: 'OTP மூலம் உள்நுழையவும்' })).toBeVisible();

  await page.getByLabel('மொழி').selectOption('hi');
  await expect(page.getByRole('heading', { name: 'OTP से साइन इन करें' })).toBeVisible();

  await page.getByLabel('भाषा').selectOption('en');
  await expect(page.getByRole('heading', { name: 'Sign in with OTP' })).toBeVisible();
});

test('support assistant passes the selected language to its API', async ({ page }) => {
  let chatPayload;
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'test-token'));
  await page.route('**/api/auth/me', async (route) => route.fulfill({ json: {
    id: 'customer-1',
    name: 'Test Customer',
    role: 'customer',
    email: 'customer@example.test',
  } }));
  await page.route('**/api/notifications', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/agent/chat', async (route) => {
    chatPayload = route.request().postDataJSON();
    await route.fulfill({ json: { reply: 'உதவி பதில்', ai_used: true } });
  });
  await page.goto('/settings');
  await page.locator('.segmented').nth(1).getByRole('button', { name: 'Tamil', exact: true }).click();
  await page.locator('.support-fab').click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByLabel('எதையும் கேளுங்கள்').fill('முன்பதிவுக்கு உதவி');
  await page.getByRole('button', { name: 'செய்தியை அனுப்பு' }).click();
  await expect(page.getByText('உதவி பதில்')).toBeVisible();
  expect(chatPayload).toMatchObject({ language: 'ta', message: 'முன்பதிவுக்கு உதவி' });
});

test('booking sheet submits a scheduled request and confirms it', async ({ page }) => {
  await mockCustomerSession(page);
  await page.route('**/api/bookings', async (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 201, json: { id: 'booking-1', status: 'pending' } })
    : route.fulfill({ json: [] }));
  await page.goto('/service/1');
  await page.getByRole('button', { name: /Book this service/ }).click();
  await page.getByLabel('Preferred date and time').fill('2027-01-15T10:30');
  await page.getByLabel('Service address').fill('42 Test Street, Chennai');
  await page.getByLabel('Service address').press('Enter');
  await expect(page.getByText('Your scheduled service request is on its way.')).toBeVisible();
  await expect(page).toHaveURL(/\/bookings$/);
  await expect(page.getByRole('heading', { name: 'My bookings' })).toBeVisible();
  await expect(page.getByRole('dialog')).not.toBeVisible();
});

test('instant booking submits manually entered location without coordinates or scheduled time', async ({ page }) => {
  await mockCustomerSession(page);
  let bookingPayload;
  await page.route('**/api/bookings', async (route) => {
    if (route.request().method() === 'POST') {
      bookingPayload = route.request().postDataJSON();
      await route.fulfill({ status: 201, json: { id: 'booking-instant', status: 'pending' } });
    } else await route.fulfill({ json: [] });
  });
  await page.goto('/service/1');
  await page.getByRole('button', { name: /Book this service/ }).click();
  await page.getByRole('button', { name: /Book now/ }).click();
  await expect(page.getByLabel('Latitude (optional)')).toHaveCount(0);
  await expect(page.getByLabel('Longitude (optional)')).toHaveCount(0);
  await page.getByLabel('Service address (required)').fill('42 Test Street, Coimbatore');
  await page.getByRole('button', { name: 'Request instant service' }).click();
  await expect(page.getByText('Your instant service request is on its way.')).toBeVisible();
  expect(bookingPayload).toMatchObject({
    booking_type: 'instant',
    address: '42 Test Street, Coimbatore',
    latitude: null,
    longitude: null,
  });
  expect(bookingPayload).not.toHaveProperty('scheduled_at');
});

test('registration opens with split-screen account selection, enforces unique mobile & professional verification docs, and completes passwordless signup', async ({ page }) => {
  let workerRegisterRequested = false;
  await page.route('**/api/auth/otp/send', async (route) => {
    const payload = route.request().postDataJSON();
    if (payload?.mobile === '+919999999991') {
      return route.fulfill({ status: 409, json: { detail: 'This mobile number is already registered. Please sign in using OTP.' } });
    }
    return route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } });
  });
  await page.route('**/api/auth/otp/verify', (route) => route.fulfill({ json: { verified: true } }));
  await page.route('**/api/auth/check-email', (route) => route.fulfill({ json: { available: true, message: null } }));
  await page.route('**/api/auth/register/worker', async (route) => {
    workerRegisterRequested = true;
    await route.fulfill({
      status: 201,
      json: {
        access_token: 'new-user-token',
        user: {
          id: 'new-1',
          name: 'Test Worker Person',
          role: 'worker',
          worker_profile: { verification_status: 'Pending', is_available: false },
        },
      },
    });
  });

  await page.goto('/register');
  await expect(page.locator('.auth-layout.register-split')).toBeVisible();
  await expect(page.getByText('ACCOUNT SETUP · STEP 1 OF 3')).toBeVisible();
  await expect(page.getByText('33%')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'How will you use Daily Utility?' })).toBeVisible();
  await expect(page.getByLabel('Create password')).toHaveCount(0);
  const sendBtn = page.getByRole('button', { name: /Send Verification Code/ });
  await expect(sendBtn).toBeDisabled();

  // Duplicate mobile displays Account Already Exists with Sign In link
  await page.getByRole('radio', { name: /I’m a professional/ }).click();
  await page.getByLabel('Mobile number').fill('+919999999991');
  await expect(sendBtn).toBeEnabled();
  await sendBtn.click();
  await expect(page.getByText('Account Already Exists')).toBeVisible();
  await expect(page.getByText('This mobile number is already registered. Please sign in using OTP.')).toBeVisible();

  // New mobile -> send OTP -> Step 2 (66%)
  await page.getByLabel('Mobile number').fill('+919876543210');
  await sendBtn.click();

  await expect(page.getByText('ACCOUNT SETUP · STEP 2 OF 3')).toBeVisible();
  await expect(page.getByText('66%')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Verify your mobile.' })).toBeVisible();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify OTP/ }).click();

  // Step 3 (100%): Professional Verification + required documents without password field
  await expect(page.getByText('ACCOUNT SETUP · STEP 3 OF 3')).toBeVisible();
  await expect(page.getByText('100%')).toBeVisible();
  await expect(page.getByLabel('Create password')).toHaveCount(0);
  await expect(page.getByLabel('Skills & experience summary')).toHaveCount(0);
  await page.getByLabel('Full legal name').fill('Test Worker Person');
  await page.getByLabel('Email address (optional)').fill('worker.person@example.test');
  await page.getByLabel('Identity document number').fill('ABCD123456');
  await page.locator('input[type="file"][required]').setInputFiles({
    name: 'aadhaar.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4\n%%EOF'),
  });
  await page.getByRole('button', { name: /Create account/ }).click();
  await expect.poll(() => workerRegisterRequested).toBe(true);
});

test('development worker login pre-fills the seeded mobile number and enters the worker workspace via OTP', async ({ page }, testInfo) => {
  let otpLoginPayload;
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: true } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', async (route) => {
    otpLoginPayload = route.request().postDataJSON();
    await route.fulfill({ json: { access_token: 'playwright-demo-token', user: { id: 'worker-1', name: 'Kumar Raj', mobile: '+919999999992', role: 'worker' } } });
  });
  await page.goto('/login');
  await expect(page.getByLabel('Password')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Forgot password?' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Worker', exact: true }).click();
  await expect(page.getByRole('button', { name: /Selected country: India \+91/ })).toBeVisible();
  await expect(page.getByLabel('Mobile number')).toHaveValue('9999999992');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  await expect(page.getByRole('switch', { name: 'Available' })).toBeVisible();
  expect(otpLoginPayload).toMatchObject({ mobile: '+919999999992', purpose: 'login', otp: '123456' });
  const navContainer = testInfo.project.name === 'mobile-chromium' ? page.locator('.bottom-nav') : page.locator('.sidebar');
  await expect(navContainer.getByRole('link', { name: 'Home' })).toBeVisible();
  await expect(navContainer.getByRole('link', { name: 'Payments' })).toBeVisible();
  await expect(navContainer.getByRole('link', { name: 'History' })).toBeVisible();
  await expect(navContainer.getByRole('link', { name: 'Alerts' })).toHaveCount(0);
  await expect(navContainer.getByRole('link', { name: 'Profile' })).toBeVisible();
  await expect(navContainer.getByRole('link', { name: 'Requests' })).toHaveCount(0);
});

test('agency signs in on the dedicated admin URL and can sign out', async ({ page }, testInfo) => {
  let loginPayload;
  await page.route('**/api/auth/admin/login', async (route) => {
    loginPayload = route.request().postDataJSON();
    await route.fulfill({ json: { access_token: 'agency-demo-token', user: { id: 'agency-1', name: 'Agency Admin', email: 'admin@workerconnect.local', role: 'agency' } } });
  });
  await page.goto('/login');
  await expect(page.getByRole('link', { name: 'Administrator sign in' })).toHaveCount(0);
  await page.goto('/admin/login');
  await page.getByLabel('Administrator email').fill('admin@workerconnect.local');
  await page.getByLabel('Password').fill('ChangeMe123!');
  await page.getByRole('button', { name: 'Sign in to admin' }).click();
  expect(loginPayload).toMatchObject({ email_or_id: 'admin@workerconnect.local', password: 'ChangeMe123!' });
  await expect(page.getByRole('heading', { name: 'Your service network' })).toBeVisible();
  const profileLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: /Profile/ })
    : page.locator('.sidebar').getByRole('link', { name: 'Profile' });
  await profileLink.click();
  await expect(page.getByRole('heading', { name: 'My profile' })).toBeVisible();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page).toHaveURL(/\/login$/);
});

test('administrator authenticates through its dedicated endpoint', async ({ page }) => {
  let loginPayload;
  await page.route('**/api/auth/admin/login', async (route) => {
    loginPayload = route.request().postDataJSON();
    await route.fulfill({
      json: {
        access_token: 'agency-admin-token',
        user: { id: 'agency-1', name: 'Agency Admin', email: 'admin@workerconnect.local', role: 'agency' },
      },
    });
  });
  await page.goto('/admin/login');
  await expect(page.getByRole('heading', { name: 'Administrator sign in' })).toBeVisible();
  await page.getByLabel('Administrator email').fill('admin@workerconnect.local');
  await page.getByLabel('Password').fill('ChangeMe123!');
  await page.getByRole('button', { name: 'Sign in to admin' }).click();
  await expect(page.getByRole('heading', { name: 'Your service network' })).toBeVisible();
  expect(loginPayload).toMatchObject({ email_or_id: 'admin@workerconnect.local', password: 'ChangeMe123!' });
  expect(loginPayload).not.toHaveProperty('role');
});

test('dark theme persists and reduced motion remains enabled', async ({ page }, testInfo) => {
  await mockCustomerSession(page);
  await page.goto('/settings');
  await page.getByRole('button', { name: 'Dark', exact: true }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const servicesLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: /Services/ })
    : page.locator('.sidebar').getByRole('link', { name: 'Services' });
  await servicesLink.click();
  await expect(page.getByLabel('Search all services')).toBeVisible();
  const directory = page.locator('.catalog-grid .service-card').first();
  await expect(directory).toBeVisible();
  await expect(directory).toHaveCSS('opacity', '1');
  await expect(directory).toHaveCSS('transform', 'none');
});

test('support assistant responds, plays speech, and handles unsupported voice input', async ({ page }) => {
  await mockCustomerSession(page);
  await page.route('**/api/bookings', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/agent/chat', (route) => route.fulfill({ json: {
    reply: 'Opening your bookings.',
    navigation: { page: 'bookings' },
    workflow: 'worker_connect_support',
    ai_used: true,
  } }));
  await page.goto('/');
  await page.locator('.support-fab').click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Daily Utility Assistant' })).toBeVisible();
  await expect(page.getByText('Online')).toBeVisible();
  await page.getByRole('button', { name: 'Start voice input' }).click();
  await expect(page.locator('.voice-orb')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Microphone unavailable' })).toBeVisible();
  await page.getByRole('button', { name: 'Switch to text chat' }).first().click();
  await page.getByRole('textbox', { name: 'Ask anything' }).fill('Where are my bookings?');
  await page.getByRole('button', { name: 'Send message' }).click();
  await expect(page).toHaveURL(/\/bookings$/);
  await expect(page.getByRole('heading', { name: 'My bookings' })).toBeVisible();
});

test('notification center loads account events and updates unread state', async ({ page }) => {
  let items = [
    { id: 'notice-1', title: 'Booking Accepted', message: 'Test Worker accepted your booking WC-1.', kind: 'booking', booking_id: 'booking-1', read: false, created_at: new Date().toISOString() },
    { id: 'notice-2', title: 'Service Completed', message: 'Your service for WC-1 has been completed.', kind: 'booking', booking_id: 'booking-1', read: false, created_at: new Date().toISOString() },
  ];
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({ json: { access_token: 'customer-demo-token', user: { id: 'customer-1', name: 'Test Customer', mobile: '+919876543210', role: 'customer' } } }));
  await page.route('**/api/notifications**', async (route) => {
    const method = route.request().method();
    const url = route.request().url();
    if (method === 'GET') return route.fulfill({ json: items });
    if (url.endsWith('/read-all')) {
      items = items.map((item) => ({ ...item, read: true }));
      return route.fulfill({ json: { updated: items.length } });
    }
    const id = url.split('/').slice(-2, -1)[0];
    items = items.map((item) => item.id === id ? { ...item, read: true } : item);
    return route.fulfill({ json: { id, read: true } });
  });
  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543210');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  await expect(page.getByRole('button', { name: 'Open notifications, 2 unread' })).toBeVisible();
  await page.getByRole('button', { name: 'Open notifications, 2 unread' }).click();
  await expect(page).toHaveURL(/\/notifications$/);
  await expect(page.getByText('Booking Accepted')).toBeVisible();
  await page.getByRole('button', { name: 'Mark read' }).first().click();
  await expect(page.getByRole('button', { name: 'Open notifications, 1 unread' })).toBeVisible();
  await page.getByRole('button', { name: 'Mark all as read' }).click();
  await expect(page.getByRole('button', { name: /Open notifications/ })).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Mark all as read' })).toBeDisabled();
});

test('customers can edit their profile and manage manual and GPS-pinned addresses', async ({ page }, testInfo) => {
  await page.context().grantPermissions(['geolocation']);
  await page.context().setGeolocation({ latitude: 11.0168, longitude: 76.9558 });
  await page.route('**/nominatim.openstreetmap.org/**', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 150));
    await route.fulfill({ json: { display_name: 'Gandhipuram, Coimbatore, Tamil Nadu 641001' } });
  });
  let user = { id: 'customer-1', name: 'Test Customer', email: 'customer@example.test', mobile: '+919876543210', role: 'customer' };
  let addresses = [];
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({ json: { access_token: 'customer-demo-token', user } }));
  await page.route('**/api/profile', async (route) => {
    user = { ...user, ...route.request().postDataJSON() };
    await route.fulfill({ json: user });
  });
  await page.route('**/api/addresses**', async (route) => {
    const method = route.request().method();
    if (method === 'GET') return route.fulfill({ json: addresses });
    if (method === 'POST') {
      addresses.push({ id: `address-${addresses.length + 1}`, ...route.request().postDataJSON() });
      return route.fulfill({ status: 201, json: addresses[addresses.length - 1] });
    }
    if (method === 'PATCH') {
      const id = route.request().url().split('/').pop();
      addresses = addresses.map((address) => address.id === id ? { ...address, ...route.request().postDataJSON() } : address);
      return route.fulfill({ json: addresses.find((address) => address.id === id) });
    }
    return route.fulfill({ status: 204 });
  });
  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543210');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  const profileLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: /Profile/ })
    : page.locator('.sidebar').getByRole('link', { name: 'Profile' });
  await profileLink.click();
  await page.getByRole('button', { name: 'Edit profile' }).click();
  await page.getByLabel('Full name').fill('Priya Customer');
  await page.getByRole('button', { name: 'Save profile' }).click();
  await expect(page.getByRole('heading', { name: 'Priya Customer' })).toBeVisible();
  await page.getByRole('link', { name: 'Edit location (manual / GPS)' }).click();
  await expect(page.getByRole('heading', { name: 'Saved addresses — manual or GPS' })).toBeVisible();
  await page.getByLabel('Address label').fill('Home');
  await page.getByLabel('Street address and area').fill('42 Sample Street, Coimbatore');
  await page.getByRole('button', { name: 'Save address' }).click();
  await expect(page.getByText('42 Sample Street, Coimbatore')).toBeVisible();
  await page.getByRole('button', { name: 'Use current GPS location' }).click();
  await expect(page.getByLabel('Latitude (optional)')).toHaveValue('11.0168000');
  await expect(page.getByLabel('Longitude (optional)')).toHaveValue('76.9558000');
  await page.getByLabel('Address label').fill('Work');
  await page.getByLabel('Street address and area').fill('1 Market Road, Coimbatore');
  await page.getByRole('button', { name: 'Save address' }).click();
  await expect(page.getByText(/GPS pin · 11\.01680, 76\.95580/)).toBeVisible();
  const servicesLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: /Services/ })
    : page.locator('.sidebar').getByRole('link', { name: 'Services' });
  await servicesLink.click();
  await page.getByRole('button', { name: /Pipe & Faucet Fix/ }).click();
  await page.getByRole('button', { name: /Book this service/ }).click();
  await page.getByLabel('Choose a saved address').selectOption({ label: 'Work · 1 Market Road, Coimbatore' });
  await expect(page.getByLabel('Service address')).toHaveValue('1 Market Road, Coimbatore');
});

test('workers can edit service area and save a private manual or GPS profile pin', async ({ page }, testInfo) => {
  await page.context().grantPermissions(['geolocation']);
  await page.context().setGeolocation({ latitude: 11.0168, longitude: 76.9558 });
  let user = {
    id: 'worker-1',
    name: 'Test Worker',
    email: 'worker@example.test',
    mobile: '+919876543211',
    role: 'worker',
    worker_profile: { category: 'Plumbing', categories: ['Plumbing'], location: 'North Coimbatore', skills: 'Plumbing', availability: 'Available', daily_pay: 1200 },
  };
  let pin = { latitude: null, longitude: null };
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({ json: { access_token: 'worker-demo-token', user } }));
  await page.route('**/api/profile/worker-location', async (route) => {
    const method = route.request().method();
    if (method === 'GET') return route.fulfill({ json: pin });
    if (method === 'PUT') {
      pin = route.request().postDataJSON();
      return route.fulfill({ json: pin });
    }
    pin = { latitude: null, longitude: null };
    return route.fulfill({ status: 204 });
  });
  await page.route('**/api/profile', async (route) => {
    user = { ...user, ...route.request().postDataJSON(), worker_profile: { ...user.worker_profile, ...route.request().postDataJSON() } };
    await route.fulfill({ json: user });
  });
  await page.route('**/api/worker/documents', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/worker/dashboard', (route) => route.fulfill({ json: { jobs: [], is_available: false, verification_status: 'Approved', earnings_completed: 0 } }));

  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543211');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  const profileLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: /Profile/ })
    : page.locator('.sidebar').getByRole('link', { name: 'Profile' });
  await profileLink.click();
  await page.getByRole('button', { name: 'Edit profile' }).click();
  await page.getByLabel('Service area').fill('South Coimbatore');
  await page.getByRole('button', { name: 'Save profile' }).click();
  await page.getByRole('button', { name: 'Edit profile' }).click();
  await expect(page.getByLabel('Service area')).toHaveValue('South Coimbatore');
  await page.getByRole('button', { name: 'Use current GPS location' }).click();
  await expect(page.getByLabel('Worker latitude')).toHaveValue('11.0168');
  await expect(page.getByLabel('Worker longitude')).toHaveValue('76.9558');
  await page.getByRole('button', { name: 'Save GPS pin' }).click();
  await expect(page.getByRole('link', { name: 'View your pin on map' })).toHaveAttribute('href', /mlat=11\.0168&mlon=76\.9558/);
  await page.getByLabel('Worker latitude').fill('11.02');
  await page.getByLabel('Worker longitude').fill('76.96');
  await page.getByRole('button', { name: 'Save GPS pin' }).click();
  await expect(page.getByRole('link', { name: 'View your pin on map' })).toHaveAttribute('href', /mlat=11\.02&mlon=76\.96/);
  await page.getByLabel('Worker latitude').fill('');
  await page.getByLabel('Worker longitude').fill('');
  await page.getByRole('button', { name: 'Remove GPS pin' }).click();
  await expect(page.getByRole('link', { name: 'View your pin on map' })).toHaveCount(0);
});

test('workers can toggle availability, accept a request, and cancel before travel', async ({ page }) => {
  let bookingStatus = 'pending';
  let available = false;
  const booking = {
    id: 'booking-worker-1',
    code: 'WC-TEST-1',
    customer_id: 'customer-1',
    service: 'Pipe & Faucet Fix',
    status: bookingStatus,
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    amount: 399,
    booking_type: 'scheduled',
  };
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({
    json: { access_token: 'worker-demo-token', user: { id: 'worker-1', name: 'Test Worker', role: 'worker' } },
  }));
  await page.route('**/api/worker/dashboard', (route) => route.fulfill({
    json: {
      jobs: bookingStatus && (available || bookingStatus !== 'pending') ? [{ ...booking, status: bookingStatus }] : [],
      is_available: available,
      verification_status: 'Approved',
      earnings_completed: 0,
    },
  }));
  await page.route('**/api/worker/availability', async (route) => {
    available = route.request().postDataJSON().is_available;
    await route.fulfill({ json: { is_available: available } });
  });
  await page.route('**/api/bookings/booking-worker-1/accept', async (route) => {
    bookingStatus = 'accepted';
    await route.fulfill({ json: { ...booking, status: bookingStatus } });
  });
  await page.route('**/api/bookings/booking-worker-1/cancel', async (route) => {
    bookingStatus = '';
    await route.fulfill({ json: { ...booking, status: 'pending' } });
  });
  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543211');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  await expect(page.getByRole('switch', { name: 'Available' })).toBeEnabled();
  await expect(page.getByRole('heading', { name: 'No current requests' })).toBeVisible();
  await page.getByRole('switch', { name: 'Available' }).click();
  await expect(page.getByRole('switch', { name: 'Available' })).toBeChecked();
  await expect(page.getByRole('button', { name: 'Accept request' })).toBeVisible();
  await page.getByRole('button', { name: 'Accept request' }).click();
  await expect(page.getByRole('button', { name: 'Cancel booking' })).toBeVisible();
  await page.getByRole('button', { name: 'Cancel booking' }).click();
  await expect(page.getByRole('heading', { name: 'No current requests' })).toBeVisible();
});

test('services page renders cards directly without intro header, location filter, or filter rows', async ({ page }) => {
  await mockCustomerSession(page);
  await page.goto('/services');
  await expect(page.getByRole('heading', { name: 'All services' })).toHaveCount(0);
  await expect(page.locator('.service-location-filter')).toHaveCount(0);
  await expect(page.locator('.filter-row')).toHaveCount(0);
  await expect(page.locator('.service-card-badge')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Pipe & Faucet Fix/ })).toBeVisible();
});

test('home remains usable on a throttled 3G connection', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop-chromium', 'The throttled-network check runs once per suite.');
  test.setTimeout(45_000);
  await mockCustomerSession(page);
  const session = await page.context().newCDPSession(page);
  await session.send('Network.enable');
  await session.send('Network.emulateNetworkConditions', {
    offline: false,
    latency: 400,
    downloadThroughput: 400 * 1024 / 8,
    uploadThroughput: 100 * 1024 / 8,
    connectionType: 'cellular3g',
  });
  await page.goto('/', { waitUntil: 'domcontentloaded', timeout: 40_000 });
  await expect(page.getByRole('searchbox').or(page.getByLabel('Search services'))).toBeVisible({ timeout: 25_000 });
  await expect(page.getByRole('button', { name: /View all services/ })).toBeVisible();
  await session.detach();
});

test('agency can manage services and the management screen passes accessibility checks', async ({ page }, testInfo) => {
  let managedService = {
    id: 1,
    name: 'Plumbing',
    category: 'Repairs',
    worker_category: 'Plumbing',
    description: 'Leaks and fixture repairs.',
    base_price: 299,
    duration: '1 hour',
    active: true,
  };
  const adminUser = { id: 'agency-1', name: 'Agency Admin', email: 'admin@workerconnect.local', role: 'agency' };
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/admin/login', (route) => route.fulfill({ json: { access_token: 'agency-demo-token', user: adminUser } }));
  await page.route('**/api/agency/services**', async (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [managedService] });
    if (route.request().method() === 'PATCH') {
      managedService = { ...managedService, ...route.request().postDataJSON() };
      return route.fulfill({ json: managedService });
    }
    return route.fulfill({ status: 204 });
  });
  await page.addInitScript(() => {
    const deniedError = { code: 1, message: 'User denied Geolocation', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 };
    Object.defineProperty(navigator, 'geolocation', {
      configurable: true,
      value: {
        getCurrentPosition: (_ok, err) => err?.(deniedError),
        watchPosition: (_ok, err) => { err?.(deniedError); return 1; },
        clearWatch: () => {},
      },
    });
  });
  await mockCustomerSession(page);
  await page.goto('/');
  await expect(page.locator('.live-location-copy > small')).toHaveText('YOUR LOCATION');
  await page.locator('.live-location-bar').click();
  await expect(page.locator('.live-location-copy > small')).toHaveText('LOCATION ACCESS');
  const homepageAccessibility = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  expect(homepageAccessibility.violations).toEqual([]);
  await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
  const darkHomepageAccessibility = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  expect(darkHomepageAccessibility.violations).toEqual([]);
  await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'light'));
  await page.unroute('**/api/auth/me');
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: adminUser }));
  await page.goto('/admin/login');
  await page.getByLabel('Administrator email').fill('admin@workerconnect.local');
  await page.getByLabel('Password').fill('ChangeMe123!');
  await page.getByRole('button', { name: 'Sign in to admin' }).click();
  const servicesLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: 'Services' })
    : page.locator('.sidebar').getByRole('link', { name: 'Services' });
  await servicesLink.click();
  await expect(page.getByRole('heading', { name: 'Service management' })).toBeVisible();
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await page.getByLabel('Service name').fill('Emergency plumbing');
  await page.getByRole('checkbox', { name: /Offer this service for free/ }).check();
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByRole('heading', { name: 'Emergency plumbing' })).toBeVisible();
  await expect(page.getByText('Repairs · Plumbing · Free')).toBeVisible();
  await expect(page.locator('[data-sonner-toast]')).toHaveCSS('opacity', '1');

  const accessibility = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  expect(accessibility.violations).toEqual([]);
});

test('admin account management displays separated user and worker reports with exports', async ({ page }, testInfo) => {
  const adminUser = { id: 'agency-1', name: 'Agency Admin', email: 'admin@workerconnect.local', mobile: '+919999999999', role: 'agency' };
  const customerRecords = [
    { id: 'cust-1', name: 'Test Customer', email: 'customer@example.test', mobile: '+919876543210', verification_status: 'Verified', account_status: 'Active', created_at: new Date().toISOString() },
  ];
  const workerRecords = [
    { id: 'work-1', name: 'Test Worker', email: 'worker@example.test', mobile: '+919876543211', service_category: 'Plumbing', verification_status: 'Verified', approval_status: 'Approved', availability_status: 'Available', account_status: 'Active', created_at: new Date().toISOString() },
  ];
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/admin/login', (route) => route.fulfill({ json: { access_token: 'agency-demo-token', user: adminUser } }));
  await page.route('**/api/agency/reports/users', (route) => route.fulfill({ json: { total: customerRecords.length, generated_at: new Date().toISOString(), records: customerRecords } }));
  await page.route('**/api/agency/reports/workers', (route) => route.fulfill({ json: { total: workerRecords.length, generated_at: new Date().toISOString(), records: workerRecords } }));
  await page.goto('/admin/login');
  await page.getByLabel('Administrator email').fill('admin@workerconnect.local');
  await page.getByLabel('Password').fill('ChangeMe123!');
  await page.getByRole('button', { name: 'Sign in to admin' }).click();
  const usersLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: 'Users' })
    : page.locator('.sidebar').getByRole('link', { name: 'Users' });
  await usersLink.click();
  await expect(page.getByRole('heading', { name: 'Account management' })).toBeVisible();
  await expect(page.locator('.report-card')).toHaveCount(2);
  await expect(page.getByRole('heading', { name: 'User Reports' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Worker Reports' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Deactivate' })).toHaveCount(0);

  await page.locator('.report-card-users').getByRole('button', { name: 'View Report' }).click();
  await expect(page.getByRole('heading', { name: 'User Reports' })).toBeVisible();
  await expect(page.getByText('Test Customer')).toBeVisible();
  await expect(page.getByText('Test Worker')).toHaveCount(0);

  await page.getByRole('button', { name: 'Back to Account management' }).click();
  await page.locator('.report-card-workers').getByRole('button', { name: 'View Report' }).click();
  await expect(page.getByRole('heading', { name: 'Worker Reports' })).toBeVisible();
  await expect(page.getByText('Test Worker')).toBeVisible();
  await expect(page.getByText('Test Customer')).toHaveCount(0);
});

test('workers can upload and remove private verification documents', async ({ page }, testInfo) => {
  let documents = [];
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({ json: { access_token: 'worker-demo-token', user: { id: 'worker-1', name: 'Test Worker', role: 'worker' } } }));
  await page.route('**/api/worker/documents', (route) => route.fulfill({ json: documents }));
  await page.route('**/api/worker/document', async (route) => {
    documents = [{ id: 'document-1', filename: 'identity.pdf', content_type: 'application/pdf', created_at: new Date().toISOString() }];
    await route.fulfill({ status: 201, json: documents[0] });
  });
  await page.route('**/api/worker/documents/document-1', async (route) => {
    documents = [];
    await route.fulfill({ status: 204 });
  });
  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543211');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  const initialDocsPromise = page.waitForResponse('**/api/worker/documents');
  const profileLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: /Profile/ })
    : page.locator('.sidebar').getByRole('link', { name: 'Profile' });
  await profileLink.click();
  await expect(page).toHaveURL(/\/profile/);
  await initialDocsPromise;
  await expect(page.getByRole('heading', { name: 'Verification documents' })).toBeVisible();
  await expect(page.getByLabel('Upload identity document')).toBeEnabled();
  await page.getByLabel('Upload identity document').setInputFiles({ name: 'identity.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 test document') });
  await expect(page.getByText('identity.pdf')).toBeVisible();
  await page.getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByText('identity.pdf')).toHaveCount(0);
});

test('booking detail displays the assigned worker location using OpenStreetMap', async ({ page }, testInfo) => {
  const booking = {
    id: 'booking-1',
    code: 'WC-TEST-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Ravi Kumar',
    worker_verification_status: 'Approved',
    service: 'Pipe & Faucet Fix',
    category: 'Plumbing',
    status: 'in_progress',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    instructions: 'Use the side entrance and call on arrival.',
    amount: 399,
    location: { latitude: 11.0168, longitude: 76.9558, updated_at: new Date().toISOString() },
    events: [{ event_type: 'status_changed', to_status: 'in_progress', created_at: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString() }],
  };
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({ json: { access_token: 'customer-demo-token', user: { id: 'customer-1', name: 'Test Customer', role: 'customer' } } }));
  await page.route('**/api/bookings', (route) => route.fulfill({ json: [booking] }));
  await page.route('**/api/bookings/booking-1', (route) => route.fulfill({ json: booking }));
  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543210');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  const bookingsLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: 'Bookings' })
    : page.locator('.sidebar').getByRole('link', { name: 'Bookings' });
  await bookingsLink.click();
  await page.locator('.booking-card').click();
  await expect(page.getByRole('heading', { name: 'Pipe & Faucet Fix' })).toBeVisible();
  await expect(page.getByText('Verified', { exact: true })).toBeVisible();
  await expect(page.getByText('Use the side entrance and call on arrival.')).toBeVisible();
  await expect(page.getByText(/Elapsed:/)).toBeVisible();
  await expect(page.getByTitle(/OpenStreetMap showing the professional's shared location/)).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open map in a new tab' })).toHaveAttribute('href', /openstreetmap\.org/);
});

test('invoice checkout waits for server-confirmed payment status', async ({ page }, testInfo) => {
  let booking = {
    id: 'booking-1',
    code: 'WC-TEST-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Ravi Kumar',
    service: 'Pipe & Faucet Fix',
    category: 'Plumbing',
    status: 'completed',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    base_amount: 399,
    service_amount: 399,
    platform_fee_amount: 0,
    platform_fee_saved_at: '2027-01-15T11:00:00Z',
    platform_fee_confirmed: true,
    platform_fee_confirmed_at: '2027-01-15T11:05:00Z',
    total_payable: 399,
    amount: 399,
    payment_status: 'not_initiated',
    invoice_status: 'not_generated',
    events: [],
    location: null,
  };
  let invoice = null;
  await page.addInitScript(() => {
    window.Razorpay = class {
      constructor(options) { this.options = options; }
      open() {
        this.options.handler({
          razorpay_order_id: 'order-test-1',
          razorpay_payment_id: 'payment-test-1',
          razorpay_signature: 'signed-test-response',
        });
      }
    };
  });
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({ json: { access_token: 'customer-demo-token', user: { id: 'customer-1', name: 'Test Customer', mobile: '+919876543210', role: 'customer' } } }));
  await page.route('**/api/bookings', (route) => route.fulfill({ json: [booking] }));
  await page.route('**/api/bookings/booking-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/invoices/booking-1', (route) => {
    if (!invoice) return route.fulfill({ status: 404, json: { detail: 'Final invoice is available only after payment is confirmed.' } });
    return route.fulfill({ json: invoice });
  });
  await page.route('**/api/payments/orders/booking-1', (route) => route.fulfill({ json: {
    key_id: 'rzp_test_public',
    order_id: 'order-test-1',
    amount: 39900,
    currency: 'INR',
    invoice_number: 'INV-TEST-1',
    prefill: { name: 'Test Customer', email: 'customer@example.test', contact: '+919876543210' },
  } }));
  await page.route('**/api/payments/verify', (route) => {
    booking = { ...booking, payment_status: 'paid', payment_method: 'online', invoice_status: 'generated', invoice_number: 'INV-TEST-1' };
    invoice = { invoice_number: 'INV-TEST-1', booking_id: 'WC-TEST-1', base_amount: 399, approved_addons: [], platform_fee_amount: 0, total_amount: 399, payment_status: 'paid', payment_method: 'online', invoice_status: 'generated' };
    return route.fulfill({ json: { status: 'paid', payment_status: 'paid', payment_method: 'online', invoice_status: 'generated', invoice_number: 'INV-TEST-1' } });
  });
  await page.route('**/api/payments/booking-1', (route) => route.fulfill({ json: { status: 'paid', payment_status: 'paid', invoice_status: 'generated', currency: 'INR' } }));
  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543210');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  const bookingsLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: 'Bookings' })
    : page.locator('.sidebar').getByRole('link', { name: 'Bookings' });
  await bookingsLink.click();
  await page.locator('.booking-card').click();
  await expect(page.getByText('Platform fee')).toBeVisible();
  await expect(page.getByText('₹0')).toBeVisible();
  await page.getByRole('button', { name: 'Pay Online' }).click();
  await expect(page.locator('.status-paid')).toBeVisible();
  await expect(page.getByTestId('final-invoice-details')).toBeVisible();
});

test('customer selects cash pending and sees invoice only after worker confirms receipt', async ({ page }, testInfo) => {
  let booking = {
    id: 'booking-cash-1',
    code: 'WC-CASH-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Ravi Kumar',
    service: 'Pipe & Faucet Fix',
    category: 'Plumbing',
    status: 'completed',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    base_amount: 399,
    service_amount: 399,
    platform_fee_amount: 50,
    platform_fee_saved_at: '2027-01-15T11:00:00Z',
    platform_fee_confirmed: true,
    platform_fee_confirmed_at: '2027-01-15T11:05:00Z',
    total_payable: 449,
    amount: 449,
    payment_status: 'not_initiated',
    invoice_status: 'not_generated',
    events: [],
    location: null,
  };
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({ json: { access_token: 'customer-demo-token', user: { id: 'customer-1', name: 'Test Customer', role: 'customer' } } }));
  await page.route('**/api/bookings', (route) => route.fulfill({ json: [booking] }));
  await page.route('**/api/bookings/booking-cash-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/invoices/booking-cash-1', (route) => route.fulfill({ status: 404, json: { detail: 'Final invoice is available only after payment is confirmed.' } }));
  await page.route('**/api/payments/booking-cash-1/cash/select', async (route) => {
    expect(route.request().method()).toBe('POST');
    booking = { ...booking, payment_status: 'pending', payment_method: 'cash' };
    await route.fulfill({ json: { payment_status: 'pending', payment_method: 'cash', invoice_status: 'not_generated' } });
  });
  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543210');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  const bookingsLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: 'Bookings' })
    : page.locator('.sidebar').getByRole('link', { name: 'Bookings' });
  await bookingsLink.click();
  await page.locator('.booking-card').click();
  await page.getByRole('button', { name: 'Cash', exact: true }).click();
  await expect(page.getByText('Payment Pending – Awaiting Worker Confirmation').first()).toBeVisible();
  await expect(page.getByTestId('final-invoice-details')).toHaveCount(0);
});

test('agency submits a partial refund with an idempotency key', async ({ page }, testInfo) => {
  const booking = {
    id: 'booking-1',
    code: 'WC-TEST-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Ravi Kumar',
    service: 'Pipe & Faucet Fix',
    category: 'Plumbing',
    status: 'completed',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    amount: 399,
    events: [],
    location: null,
  };
  let refunds = [];
  let refundRequest;
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/admin/login', (route) => route.fulfill({ json: { access_token: 'agency-demo-token', user: { id: 'agency-1', name: 'Agency Admin', email: 'admin@example.test', role: 'agency' } } }));
  await page.route('**/api/bookings', (route) => route.fulfill({ json: [booking] }));
  await page.route('**/api/bookings/booking-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/invoices/booking-1', (route) => route.fulfill({ json: { invoice_number: 'INV-TEST-1', total_amount: 399, payment_status: 'paid' } }));
  await page.route('**/api/payments/booking-1/refunds', async (route) => {
    if (route.request().method() === 'POST') {
      refundRequest = {
        body: route.request().postDataJSON(),
        idempotencyKey: route.request().headers()['idempotency-key'],
      };
      refunds = [{
        id: 'refund-test-1',
        amount_paise: 10000,
        status: 'pending',
        reason: 'Customer request',
        created_at: new Date().toISOString(),
      }];
      await route.fulfill({ json: refunds[0] });
      return;
    }
    await route.fulfill({ json: refunds });
  });
  await page.goto('/admin/login');
  await page.getByLabel('Administrator email').fill('admin@example.test');
  await page.getByLabel('Password').fill('AgencyPass123!');
  await page.getByRole('button', { name: 'Sign in to admin' }).click();
  const bookingsLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: 'Bookings' })
    : page.locator('.sidebar').getByRole('link', { name: 'Bookings' });
  await bookingsLink.click();
  await page.locator('.booking-card').click();
  await expect(page.getByRole('heading', { name: 'Manage refunds' })).toBeVisible();
  await page.getByLabel('Refund amount in INR (leave blank to refund the remaining balance)').fill('100');
  await page.getByLabel('Reason').fill('Customer request');
  await page.getByRole('button', { name: 'Submit refund' }).click();
  await expect(page.getByText('A refund is awaiting provider confirmation.')).toBeVisible();
  expect(refundRequest.body.amount_paise).toBe(10000);
  expect(refundRequest.idempotencyKey).toMatch(/^[a-z0-9-]{36}$/i);
});

test('workers explicitly start and stop live location sharing', async ({ page }, testInfo) => {
  const booking = {
    id: 'booking-1',
    code: 'WC-TEST-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Test Worker',
    service: 'Pipe & Faucet Fix',
    status: 'accepted',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    amount: 399,
    events: [],
    location: null,
  };
  let shared = 0;
  await page.context().grantPermissions(['geolocation']);
  await page.context().setGeolocation({ latitude: 11.0168, longitude: 76.9558 });
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/otp/send', (route) => route.fulfill({ json: { message: 'Verification code sent', expires_in_seconds: 300 } }));
  await page.route('**/api/auth/login/otp', (route) => route.fulfill({ json: { access_token: 'worker-demo-token', user: { id: 'worker-1', name: 'Test Worker', role: 'worker' } } }));
  await page.route('**/api/bookings', (route) => route.fulfill({ json: [booking] }));
  await page.route('**/api/bookings/booking-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/bookings/booking-1/location', async (route) => {
    shared += 1;
    await route.fulfill({ json: { booking_id: 'booking-1', latitude: 11.0168, longitude: 76.9558 } });
  });
  await page.goto('/login');
  await page.getByLabel('Mobile number').fill('+919876543211');
  await page.getByRole('button', { name: /Send OTP/ }).click();
  await page.getByLabel('Verification digit 1').fill('123456');
  await page.getByRole('button', { name: /Verify & sign in/ }).click();
  await expect(page.getByRole('switch', { name: 'Available' })).toBeVisible();
  const bookingsLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: 'History' })
    : page.locator('.sidebar').getByRole('link', { name: 'History' });
  await bookingsLink.click();
  await page.locator('.booking-card').click();
  await page.getByRole('button', { name: 'Start sharing my location' }).click();
  await expect.poll(() => shared).toBeGreaterThan(0);
  await expect(page.getByText(/Sharing live location · updated/)).toBeVisible();
  await page.getByRole('button', { name: 'Stop sharing my location' }).click();
  await expect(page.getByRole('button', { name: 'Start sharing my location' })).toBeVisible();
  await expect(page.getByTitle(/OpenStreetMap showing the professional's shared location/)).toHaveCount(0);
});

test('worker location sharing shows clear errors on permission denial and server outage', async ({ page }) => {
  const booking = {
    id: 'booking-geo-err-1',
    code: 'WC-GEO-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Test Worker',
    service: 'Pipe & Faucet Fix',
    status: 'accepted',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    amount: 399,
    events: [],
    location: null,
  };
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: false } }));
  await page.route('**/api/auth/login', (route) => route.fulfill({ json: { access_token: 'worker-demo-token', user: { id: 'worker-1', name: 'Test Worker', role: 'worker' } } }));
  await page.route('**/api/bookings/booking-geo-err-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/bookings/booking-geo-err-1/location', (route) => route.abort('failed'));

  // 1. Permission denied error
  await page.addInitScript(() => {
    localStorage.setItem('worker-connect.access-token', 'worker-demo-token');
    Object.defineProperty(navigator, 'geolocation', {
      configurable: true,
      value: {
        getCurrentPosition(_ok, err) { err({ code: 1, PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3, message: 'User denied' }); },
        watchPosition() { return 1; },
        clearWatch() {},
      },
    });
  });
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: 'worker-1', name: 'Test Worker', role: 'worker' } }));
  await page.goto('/booking/booking-geo-err-1');
  await page.getByRole('button', { name: 'Start sharing my location' }).click();
  await expect(page.getByText('Location permission denied. Please allow location access.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start sharing my location' })).toBeVisible();

  // 2. Backend server unavailable replaces raw "Failed to fetch"
  await page.evaluate(() => {
    Object.defineProperty(navigator, 'geolocation', {
      configurable: true,
      value: {
        getCurrentPosition(ok) { ok({ coords: { latitude: 11.0168, longitude: 76.9558, accuracy: 10 } }); },
        watchPosition() { return 1; },
        clearWatch() {},
      },
    });
  });
  await page.getByRole('button', { name: 'Start sharing my location' }).click();
  await expect(page.getByText('Unable to connect to the server. Please try again.')).toBeVisible();
  await expect(page.getByText(/Failed to fetch/i)).toHaveCount(0);
});

test('Arrival OTP is visible only when Arrived, transitions booking to In Progress, and keeps Completion OTP separate', async ({ page }) => {
  let booking = {
    id: 'booking-complete-fee-1',
    code: 'WC-FEE-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Test Worker',
    service: 'AC repair & servicing',
    status: 'accepted',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    base_amount: 499,
    amount: 499,
    booking_otp: null,
    completion_otp: null,
    booking_otp_verified: false,
    completion_otp_verified: false,
    events: [],
    charges: [],
    location: null,
  };
  let invoice = null;
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'worker-demo-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: 'worker-1', name: 'Test Worker', role: 'worker' } }));
  await page.route('**/api/bookings/booking-complete-fee-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/bookings/booking-complete-fee-1/messages', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/bookings/booking-complete-fee-1/verify-otp', async (route) => {
    const body = route.request().postDataJSON();
    if (body.kind === 'booking') {
      if (body.otp !== '4821') {
        return route.fulfill({ status: 400, json: { detail: 'Incorrect Arrival OTP. 4 attempt(s) remaining.' } });
      }
      booking = { ...booking, status: 'in_progress', booking_otp_verified: true };
      return route.fulfill({ json: booking });
    }
    expect(body.kind).toBe('completion');
    if (body.otp !== '7394') {
      return route.fulfill({ status: 400, json: { detail: 'Incorrect Completion OTP. 4 attempt(s) remaining.' } });
    }
    booking = { ...booking, status: 'completed', completion_otp_verified: true };
    invoice = {
      id: 'inv-1',
      invoice_number: 'INV-FEE-1',
      booking_id: booking.code,
      base_amount: 499,
      approved_addons: [],
      platform_fee_amount: 0,
      platform_fee_set_at: null,
      total_amount: 499,
      payment_status: 'unpaid',
    };
    return route.fulfill({ json: booking });
  });
  await page.route('**/api/bookings/booking-complete-fee-1/status', async (route) => {
    const body = route.request().postDataJSON();
    booking = { ...booking, status: body.status };
    if (body.status === 'completed') {
      invoice = {
        id: 'inv-1',
        invoice_number: 'INV-FEE-1',
        booking_id: booking.code,
        base_amount: 499,
        approved_addons: [],
        platform_fee_amount: 0,
        platform_fee_set_at: null,
        total_amount: 499,
        payment_status: 'unpaid',
      };
    }
    await route.fulfill({ json: booking });
  });
  await page.route('**/api/invoices/booking-complete-fee-1', (route) => {
    if (!invoice) return route.fulfill({ status: 404, json: { detail: 'Not ready' } });
    return route.fulfill({ json: invoice });
  });
  await page.route('**/api/invoices/booking-complete-fee-1/platform-fee', async (route) => {
    const fee = route.request().postDataJSON().platform_fee;
    const nowIso = new Date().toISOString();
    invoice = {
      ...invoice,
      platform_fee_amount: fee,
      platform_fee_set_at: nowIso,
      total_amount: 499 + fee,
    };
    booking = {
      ...booking,
      platform_fee_amount: fee,
      platform_fee_saved_at: nowIso,
      platform_fee_confirmed: true,
      platform_fee_confirmed_at: nowIso,
      total_payable: 499 + fee,
      amount: 499 + fee,
    };
    await route.fulfill({ json: invoice });
  });

  await page.goto('/booking/booking-complete-fee-1');

  // Accepted & On The Way -> Arrival Verification MUST NOT appear
  await expect(page.getByText('Arrival Verification')).toHaveCount(0);
  await page.getByRole('button', { name: 'On The Way' }).click();
  await expect(page.getByText('Arrival Verification')).toHaveCount(0);

  // Worker marks Arrived -> Arrival Verification appears (without leaking code)
  await page.getByRole('button', { name: 'Arrived' }).click();
  await expect(page.getByText('Arrival Verification')).toBeVisible();
  await expect(page.getByText('4821')).toHaveCount(0);

  // Incorrect OTP is rejected and status stays Arrived
  await page.getByLabel('Arrival OTP').fill('0000');
  await page.getByRole('button', { name: 'Verify OTP' }).click();
  await expect(page.getByText(/Incorrect Arrival OTP/).first()).toBeVisible();
  await expect(page.locator('.status-arrived')).toBeVisible();

  // Correct Arrival OTP verifies and moves booking to In Progress; separate Completion OTP form appears
  await page.getByLabel('Arrival OTP').fill('4821');
  await page.getByRole('button', { name: 'Verify OTP' }).click();
  await expect(page.locator('.status-in-progress')).toBeVisible();
  await expect(page.getByText('Arrival OTP: Verified')).toBeVisible();
  await expect(page.getByLabel('Arrival OTP')).toHaveCount(0);
  await expect(page.getByLabel('Customer Completion OTP')).toBeVisible();

  // Platform Fee MUST NOT appear before Mark as Complete
  await expect(page.getByLabel('Platform Fee (₹)')).toHaveCount(0);

  // Complete via Completion OTP -> Platform Fee form appears ONLY for assigned worker after completion
  await page.getByLabel('Customer Completion OTP').fill('7394');
  await page.getByRole('button', { name: 'Verify & complete job' }).click();
  await expect(page.getByLabel('Platform Fee (₹)')).toBeVisible();
  await expect(page.getByLabel('Platform Fee (₹)')).toHaveValue('');
  await expect(page.getByText('Arrival OTP: Verified')).toBeVisible();
  await expect(page.getByText('Completion OTP verified.')).toBeVisible();

  for (const invalidFee of ['100.50', '-100', 'abc']) {
    await page.getByLabel('Platform Fee (₹)').fill(invalidFee);
    await page.getByRole('button', { name: 'Save and Confirm' }).click();
    await expect(page.getByRole('alert').filter({ hasText: /whole rupee amount/i })).toBeVisible();
  }
  await page.getByLabel('Platform Fee (₹)').fill('50');
  await page.getByRole('button', { name: 'Save and Confirm' }).click();
  await expect(page.locator('.invoice-summary')).toContainText('₹549');
});

test('admin cannot edit platform fee; assigned worker enters fee and confirms cash Payment Received', async ({ page }) => {
  let booking = {
    id: 'booking-pay-flow-1',
    code: 'WC-PAY-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Test Worker',
    service: 'AC repair',
    status: 'completed',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    base_amount: 499,
    service_amount: 499,
    platform_fee_amount: null,
    platform_fee_saved_at: null,
    platform_fee_confirmed: false,
    platform_fee_confirmed_at: null,
    total_payable: 499,
    amount: 499,
    payment_status: 'not_initiated',
    payment_method: null,
    invoice_status: 'not_generated',
    events: [],
    charges: [],
    location: null,
  };
  let invoice = null;
  let currentRole = 'agency';
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'agency-demo-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: currentRole === 'agency' ? 'agency-1' : 'worker-1', name: currentRole, role: currentRole } }));
  await page.route('**/api/bookings/booking-pay-flow-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/bookings/booking-pay-flow-1/messages', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/invoices/booking-pay-flow-1', (route) => {
    if (!invoice) return route.fulfill({ status: 404, json: { detail: 'Final invoice is available only after payment is confirmed.' } });
    return route.fulfill({ json: invoice });
  });
  await page.route('**/api/invoices/booking-pay-flow-1/platform-fee', async (route) => {
    const fee = route.request().postDataJSON().platform_fee;
    const ts = new Date().toISOString();
    booking = { ...booking, platform_fee_amount: fee, platform_fee_saved_at: ts, platform_fee_confirmed: true, platform_fee_confirmed_at: ts, total_payable: 499 + fee, amount: 499 + fee };
    await route.fulfill({ json: { base_amount: 499, platform_fee_amount: fee, total_amount: 499 + fee, invoice_status: 'not_generated' } });
  });
  await page.route('**/api/payments/booking-pay-flow-1/cash/receive', async (route) => {
    booking = { ...booking, payment_status: 'paid', payment_method: 'cash', invoice_status: 'generated', invoice_number: 'INV-PAY-1' };
    invoice = { invoice_number: 'INV-PAY-1', booking_id: 'WC-PAY-1', base_amount: 499, platform_fee_amount: 100, total_amount: 599, payment_status: 'paid', payment_method: 'cash', invoice_status: 'generated' };
    await route.fulfill({ json: { payment_status: 'paid', payment_method: 'cash', invoice_status: 'generated', invoice_number: 'INV-PAY-1' } });
  });

  // Admin must NOT see Platform Fee input or Save and Confirm controls
  await page.goto('/booking/booking-pay-flow-1');
  await expect(page.getByLabel('Platform Fee (₹)')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Save and Confirm' })).toHaveCount(0);

  // Assigned worker enters fee -> persists on reload -> receives cash
  currentRole = 'worker';
  await page.reload();
  await page.getByLabel('Platform Fee (₹)').fill('100');
  await page.getByRole('button', { name: 'Save and Confirm' }).click();
  await expect(page.locator('.invoice-summary')).toContainText('₹599');

  booking = { ...booking, payment_method: 'cash', payment_status: 'pending' };
  await page.reload();
  await expect(page.getByLabel('Platform Fee (₹)')).toHaveValue('100');
  await page.getByRole('button', { name: 'Payment Received' }).click();
  await page.getByRole('button', { name: 'Confirm Payment Received' }).click();
  await expect(page.getByTestId('final-invoice-details')).toBeVisible();
});

test('customer booking details shows Arrival OTP only and updates to Verified without exposing active code', async ({ page }) => {
  let customerBooking = {
    id: 'booking-cust-otp-1',
    code: 'WC-CUST-1',
    customer_id: 'customer-1',
    worker_id: 'worker-1',
    worker: 'Test Worker',
    service: 'Pipe & Faucet Fix',
    status: 'arrived',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    amount: 299,
    booking_otp: '0427',
    completion_otp: null,
    booking_otp_verified: false,
    events: [],
    charges: [],
    location: null,
  };
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'customer-demo-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: 'customer-1', name: 'Test Customer', role: 'customer' } }));
  await page.route('**/api/bookings/booking-cust-otp-1', (route) => route.fulfill({ json: customerBooking }));
  await page.route('**/api/bookings/booking-cust-otp-1/messages', (route) => route.fulfill({ json: [] }));

  await page.goto('/booking/booking-cust-otp-1');
  await expect(page.getByText('Arrival OTP')).toBeVisible();
  await expect(page.getByText('0427')).toBeVisible();
  await expect(page.getByText('Share this code with the worker when they arrive at your location.')).toBeVisible();
  await expect(page.getByText('Job Completion OTP')).toHaveCount(0);
  await expect(page.getByText(/after the service is completed/i)).toHaveCount(0);

  // After worker verifies OTP, customer sees Verified status and active code is removed
  customerBooking = { ...customerBooking, status: 'in_progress', booking_otp: null, booking_otp_verified: true };
  await page.reload();
  await expect(page.getByText('Arrival OTP: Verified')).toBeVisible();
  await expect(page.getByText('0427')).toHaveCount(0);
  await expect(page.locator('.status-in-progress')).toBeVisible();
});

test('customer sees Finding a Worker before accept, then Worker Card with Call tel: link and Chat after accept', async ({ page }) => {
  let booking = {
    id: 'booking-worker-card-1',
    code: 'WC-CARD-1',
    customer_id: 'customer-1',
    worker_id: null,
    worker: null,
    worker_details: null,
    service: 'Pipe & Faucet Fix',
    category: 'Plumbing',
    status: 'pending',
    date: '2027-01-15T10:30:00Z',
    address: '42 Test Street, Coimbatore',
    amount: 299,
    unread_message_count: 0,
    events: [],
    charges: [],
    location: null,
  };
  let messages = [];
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'customer-demo-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: 'customer-1', name: 'Test Customer', role: 'customer' } }));
  await page.route('**/api/bookings/booking-worker-card-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/bookings/booking-worker-card-1/messages', async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      const item = { id: 'm-1', sender_id: 'customer-1', sender_name: 'Test Customer', sender_role: 'customer', message: body.message, created_at: new Date().toISOString() };
      messages = [...messages, item];
      return route.fulfill({ status: 201, json: item });
    }
    return route.fulfill({ json: messages });
  });
  await page.route('**/api/bookings/booking-worker-card-1/messages/read', (route) => route.fulfill({ json: { unread_count: 0 } }));

  await page.goto('/booking/booking-worker-card-1');
  await expect(page.getByText('Finding a Worker')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Call Worker' })).toHaveCount(0);

  booking = {
    ...booking,
    status: 'accepted',
    worker_id: 'worker-1',
    worker: 'Ramesh S.',
    worker_details: {
      name: 'Ramesh S.',
      category: 'Plumbing',
      verified: true,
      rating: 4.9,
      review_count: 14,
      phone: '+919999999992',
    },
  };
  await page.reload();
  await expect(page.getByText('Ramesh S.')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Call Worker' })).toHaveAttribute('href', 'tel:+919999999992');
  await page.getByRole('button', { name: 'Message Worker' }).click();
  await page.getByLabel('Write a message…').fill('Please call at the gate');
  await page.getByRole('button', { name: 'Send message' }).click();
  await expect(page.getByText('Please call at the gate')).toBeVisible();
});

test('worker sees customer mobile, Call Customer tel link, NOW for instant and AM/PM schedule for scheduled requests before accepting', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'worker-demo-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: 'worker-1', name: 'Test Worker', role: 'worker' } }));
  await page.route('**/api/worker/dashboard', (route) => route.fulfill({
    json: {
      is_available: true,
      verification_status: 'Approved',
      earnings_completed: 0,
      jobs: [
        {
          id: 'job-instant-1',
          code: 'WC-INST-1',
          customer_id: 'cust-1',
          customer: 'Asha Devi',
          customer_details: { name: 'Asha Devi', address: '12 Race Course Rd, Coimbatore', phone: '+919876543210' },
          service: 'Switch & Socket Repair',
          status: 'pending',
          booking_type: 'instant',
          date: '2026-12-19T06:00:00Z',
          scheduled_at: null,
          address: '12 Race Course Rd, Coimbatore',
          amount: 249,
        },
        {
          id: 'job-sched-1',
          code: 'WC-SCHED-1',
          customer_id: 'cust-2',
          customer: 'Karthik Raja',
          customer_details: { name: 'Karthik Raja', address: '99 Avinashi Rd, Coimbatore', phone: '+919876500002' },
          service: 'Pipe & Faucet Fix',
          status: 'pending',
          booking_type: 'scheduled',
          date: '2026-12-22T05:00:00Z',
          scheduled_at: '2026-12-22T05:00:00Z',
          address: '99 Avinashi Rd, Coimbatore',
          amount: 399,
        },
      ],
    },
  }));

  await page.goto('/');
  const instantCard = page.locator('.job-card').filter({ hasText: 'WC-INST-1' });
  await expect(instantCard).toContainText('INSTANT');
  await expect(instantCard).toContainText('NOW');
  await expect(instantCard).toContainText('+919876543210');
  await expect(instantCard.getByRole('link', { name: 'Call Customer' })).toHaveAttribute('href', 'tel:+919876543210');

  const schedCard = page.locator('.job-card').filter({ hasText: 'WC-SCHED-1' });
  await expect(schedCard).toContainText('SCHEDULED');
  await expect(schedCard).toContainText('Scheduled Date');
  await expect(schedCard).toContainText('Scheduled Time');
  await expect(schedCard).toContainText(/\b(AM|PM)\b/);
  await expect(schedCard).not.toContainText('NOW');
  await expect(schedCard).toContainText('+919876500002');
  await expect(schedCard.getByRole('link', { name: 'Call Customer' })).toHaveAttribute('href', 'tel:+919876500002');
});

test('booking details places Payment and Invoice above Work Documentation, Customer Messages, and Report Issue', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'worker-demo-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: 'worker-1', name: 'Test Worker', role: 'worker' } }));
  await page.route('**/api/bookings/booking-order-1', (route) => route.fulfill({
    json: {
      id: 'booking-order-1',
      code: 'WC-ORDER-1',
      customer_id: 'customer-1',
      customer: 'Priya Sundaram',
      customer_details: { name: 'Priya Sundaram', address: '42 Test Street, Coimbatore', phone: '+919999999991' },
      worker_id: 'worker-1',
      worker: 'Test Worker',
      service: 'Pipe & Faucet Fix',
      status: 'completed',
      booking_type: 'scheduled',
      date: '2026-12-22T05:00:00Z',
      scheduled_at: '2026-12-22T05:00:00Z',
      address: '42 Test Street, Coimbatore',
      amount: 499,
      base_amount: 399,
      service_amount: 399,
      platform_fee_amount: 100,
      platform_fee_saved_at: '2026-12-22T06:00:00Z',
      platform_fee_confirmed: true,
      platform_fee_confirmed_at: '2026-12-22T06:00:00Z',
      total_payable: 499,
      payment_method: 'cash',
      payment_status: 'paid',
      invoice_status: 'generated',
      invoice_number: 'INV-ORDER-1',
      booking_otp_verified: true,
      completion_otp_verified: true,
      work_photos: [],
      events: [],
      charges: [],
      location: null,
    },
  }));
  await page.route('**/api/invoices/booking-order-1', (route) => route.fulfill({
    json: {
      invoice_number: 'INV-ORDER-1',
      booking_id: 'WC-ORDER-1',
      base_amount: 399,
      platform_fee_amount: 100,
      total_amount: 499,
      payment_method: 'cash',
      payment_status: 'paid',
      paid_at: '2026-12-22T06:10:00Z',
    },
  }));
  await page.route('**/api/bookings/booking-order-1/payment-status', (route) => route.fulfill({
    json: { payment_status: 'paid', payment_method: 'cash', invoice_status: 'generated', status: 'paid' },
  }));
  await page.route('**/api/bookings/booking-order-1/messages', (route) => route.fulfill({ json: [] }));

  await page.goto('/booking/booking-order-1');
  await expect(page.locator('.invoice-summary')).toBeVisible();
  await expect(page.locator('.work-gallery-card')).toBeVisible();
  await expect(page.locator('.booking-chat-card')).toBeVisible();
  await expect(page.locator('.booking-safety-actions')).toBeVisible();

  const orderOk = await page.evaluate(() => {
    const tracking = document.querySelector('.tracking-card');
    const otp = document.querySelector('.otp-trust-card');
    const invoice = document.querySelector('.invoice-summary');
    const gallery = document.querySelector('.work-gallery-card');
    const chat = document.querySelector('.booking-chat-card');
    const report = document.querySelector('.booking-safety-actions');
    if (!tracking || !otp || !invoice || !gallery || !chat || !report) return false;
    const follows = (a, b) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    return (
      follows(tracking, otp)
      && follows(otp, invoice)
      && follows(invoice, gallery)
      && follows(gallery, chat)
      && follows(chat, report)
    );
  });
  expect(orderOk).toBe(true);
});

test('customer homepage removes promotional offers, around-you sections, and services page shows unique images and full translations', async ({ page }, testInfo) => {
  await mockCustomerSession(page);
  await page.route('**/api/workers/discover', (route) => route.fulfill({
    json: [{ id: 'wrk-1', name: 'Ramesh S.', category: 'Plumbing', location: 'Coimbatore', working_hours: '08:00-20:00', rating: 4.9, review_count: 18, experience_years: 5, is_available: true }],
  }));
  await page.goto('/');
  await expect(page.locator('.promo-carousel')).toHaveCount(0);
  await expect(page.getByText('Sparkling Home Deep Clean')).toHaveCount(0);
  await expect(page.getByText('Instant Plumbing Dispatch')).toHaveCount(0);
  await expect(page.getByText('Summer AC Checkup Offer')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Popular around you' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'People Around You' })).toHaveCount(0);
  await expect(page.getByText('Top-rated nearby professionals')).toHaveCount(0);
  await expect(page.getByText('People you can trust')).toHaveCount(0);
  await expect(page.locator('.provider-grid')).toHaveCount(0);
  await expect(page.locator('.trust-strip')).toHaveCount(0);
  await expect(page.locator('.floating-subcategories')).toHaveCount(0);
  await expect(page.locator('.floating-sub-pill')).toHaveCount(0);
  await expect(page.locator('.floating-categories-band').getByText('Pipe Leakage')).toHaveCount(0);
  await page.locator('.category-circle').nth(1).focus();
  await expect(page.locator('.category-circle').nth(1)).toHaveClass(/is-selected/);
  await expect(page.locator('.floating-subcategories')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /View all services/ })).toBeVisible();

  await page.route('**/api/services', async (route) => route.fulfill({ json: [
    { id: 1, name: 'Deep Home Cleaning', category: 'Housekeeping', worker_category: 'Housekeeping', description: 'A careful clean for the whole home.', base_price: 49, duration: '2–3 hrs', rating: 4.9, review_count: 312 },
    { id: 2, name: 'Pipe & Faucet Fix', category: 'Plumbing', worker_category: 'Plumbing', description: 'Leak checks and faucet repairs.', base_price: 39, duration: '1–2 hrs', rating: 0, review_count: 0 },
  ] }));
  await page.goto('/services');
  await expect(page.getByRole('button', { name: 'Open multi-service cart' })).toHaveCount(0);
  await expect(page.locator('.filter-row')).toHaveCount(0);
  await expect(page.locator('.service-card-badge')).toHaveCount(0);
  await expect(page.locator('.service-card-body small')).toHaveCount(0);
  await expect(page.locator('.service-card-footer-actions')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add to cart' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add to Wishlist' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Compare' })).toHaveCount(0);
  await expect(page.getByText('0.0')).toHaveCount(0);
  await expect(page.getByText('(0 reviews)')).toHaveCount(0);
  await expect(page.getByText('4.9')).toBeVisible();
  await expect(page.getByText('(312 reviews)')).toBeVisible();
  await expect(page.getByText('15% OFF')).toHaveCount(0);
  await expect(page.getByText('POPULAR')).toHaveCount(0);
  await expect(page.getByText('New', { exact: true })).toHaveCount(0);
  const cardImgSrcs = await page.locator('.catalog-grid .service-card img').evaluateAll((els) => els.map((img) => img.getAttribute('src')));
  expect(cardImgSrcs.length).toBeGreaterThan(1);
  expect(new Set(cardImgSrcs).size).toBe(cardImgSrcs.length);

  const servicesLink = testInfo.project.name === 'mobile-chromium'
    ? page.locator('.bottom-nav').getByRole('link', { name: /Services|சேவைகள்|सेवाएँ/ })
    : page.locator('.sidebar').getByRole('link', { name: /Services|சேவைகள்|सेवाएँ/ });
  await page.goto('/settings');
  await page.locator('.segmented').nth(1).getByRole('button', { name: 'Tamil', exact: true }).click();
  await servicesLink.click();
  await expect(page.getByText('ஆழமான வீட்டு சுத்தம்').first()).toBeVisible();
  await expect(page.getByText('குழாய் கசிவு & குழாய் பழுதுபார்ப்பு').or(page.getByText('முழு வீட்டிற்கும் கவனமான சுத்தம்.')).first()).toBeVisible();
  await page.goto('/settings');
  await page.locator('.segmented').nth(1).locator('button').nth(2).click();
  await servicesLink.click();
  await expect(page.getByText('गहरी घर की सफाई').first()).toBeVisible();
});

test('public share tracking deep link displays read-only live status without requiring login', async ({ page }) => {
  await page.route('**/api/track/demo-share-token-xyz', (route) => route.fulfill({
    json: {
      booking_code: 'WC-SHARE123',
      service_name: 'AC repair & servicing',
      service_category: 'AC & Appliances',
      status: 'on_the_way',
      booking_type: 'instant',
      scheduled_at: '2026-12-21T10:00:00Z',
      service_location: 'RS Puram, Coimbatore',
      worker: {
        name: 'Arjun K',
        category: 'AC & Appliances',
        verified: true,
        rating: 4.9,
        review_count: 24,
        avatar_url: null,
      },
      tracking_active: true,
      location: {
        latitude: 11.0155,
        longitude: 76.9612,
        distance_km: 1.4,
        eta_minutes: 6,
        updated_at: '2026-12-21T10:05:00Z',
      },
      updated_at: '2026-12-21T10:05:00Z',
      expires_at: '2026-12-28T10:00:00Z',
    },
  }));
  await page.goto('/track/demo-share-token-xyz');
  await expect(page.getByText('Read-Only Live Tracking')).toBeVisible();
  await expect(page.getByText('WC-SHARE123')).toBeVisible();
  await expect(page.getByText('Arjun K')).toBeVisible();
  await expect(page.getByText('RS Puram, Coimbatore')).toBeVisible();
  await expect(page.getByText('Professional location')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cancel booking' })).toHaveCount(0);
});

test('Help opens redesigned Daily Utility Chatbot with quick options, live DB answers, translations, and removes AI Photo Issue Detection', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'customer-demo-token'));
  await page.route('**/api/auth/me', async (route) => route.fulfill({
    json: { id: 'customer-1', name: 'Asha', role: 'customer', mobile: '+919876543210' },
  }));
  await page.route('**/api/agent/chat', async (route) => {
    const body = route.request().postDataJSON();
    const msg = String(body?.message || '');
    if (/plumbing/i.test(msg)) {
      return route.fulfill({
        json: {
          reply: 'Here is what we currently offer under Plumbing:\n\nSubcategories: Drainage, Pipe Leakage, Tap & Faucet',
          quick_replies: ['How to Book', 'Service Categories'],
          actions: [{ label: 'Open Plumbing', path: '/services?category=Plumbing' }],
          ai_used: false,
        },
      });
    }
    if (/price|ac service/i.test(msg)) {
      return route.fulfill({
        json: {
          reply: 'Here are the current service prices from our catalogue:\n• AC Service & Gas Check (AC & Appliances): ₹799',
          quick_replies: ['How to Book'],
          actions: [{ label: 'View AC & Appliances', path: '/services?category=AC%20%26%20Appliances' }],
          ai_used: false,
        },
      });
    }
    if (/track|booking status/i.test(msg)) {
      return route.fulfill({
        json: {
          reply: 'Your latest booking WC-ALPHA-1 (Pipe & Faucet Fix) is currently accepted.',
          actions: [{ label: 'Open WC-ALPHA-1', path: '/booking/booking-1' }],
          ai_used: false,
        },
      });
    }
    if (/contact support/i.test(msg)) {
      return route.fulfill({
        json: {
          reply: 'You can reach Daily Utility support directly from any booking via Report Issue / Raise Dispute.',
          actions: [{ label: 'Open My Bookings', path: '/bookings' }],
          ai_used: false,
        },
      });
    }
    return route.fulfill({
      json: {
        reply: 'We offer several home services. Which category are you interested in?\n\n• AC & Appliances\n• Home cleaning\n• Electrical\n• Plumbing',
        quick_replies: ['Plumbing', 'AC & Appliances', 'Contact Support'],
        actions: [{ label: 'Browse All Services', path: '/services' }],
        ai_used: false,
      },
    });
  });

  await page.route('**/api/bookings', async (route) => route.fulfill({ json: [] }));
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Detect service from photo' })).toHaveCount(0);
  await expect(page.getByText('AI Photo Issue Detection')).toHaveCount(0);

  await page.locator('.support-fab').click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('heading', { name: 'Daily Utility Assistant' })).toBeVisible();
  await expect(dialog.getByText('Online')).toBeVisible();
  await expect(dialog.getByText(/Hello! Welcome to Daily Utility\./)).toBeVisible();
  for (const label of [
    'Create a booking for me',
    'My Bookings',
    'Find a Service',
    'Pricing Information',
    'Track My Booking',
    'Payment & Invoice',
  ]) {
    await expect(dialog.getByRole('button', { name: label })).toBeVisible();
  }

  await dialog.getByRole('button', { name: 'Find a Service' }).click();
  await expect(dialog.getByText(/Which category are you interested in\?/)).toBeVisible();
  await dialog.getByRole('button', { name: 'Plumbing', exact: true }).click();
  await expect(dialog.getByText(/Drainage, Pipe Leakage, Tap & Faucet/)).toBeVisible();

  await dialog.getByRole('textbox', { name: 'Ask anything' }).fill('What is the price for AC service?');
  await dialog.getByRole('button', { name: 'Send message' }).click();
  await expect(dialog.getByText(/₹799/)).toBeVisible();

  await dialog.getByRole('textbox', { name: 'Ask anything' }).fill('What is my booking status?');
  await dialog.getByRole('button', { name: 'Send message' }).click();
  await expect(dialog.getByText(/Your latest booking WC-ALPHA-1/)).toBeVisible();
  await expect(dialog.getByRole('button', { name: /Open WC-ALPHA-1/ })).toBeVisible();

  await dialog.getByRole('textbox', { name: 'Ask anything' }).fill('Contact Support');
  await dialog.getByRole('button', { name: 'Send message' }).click();
  await dialog.getByRole('button', { name: /Open My Bookings/ }).click();
  await expect(page).toHaveURL(/\/bookings$/);

  await page.goto('/settings');
  await page.locator('.segmented').nth(1).getByRole('button', { name: 'Tamil', exact: true }).click();
  await page.locator('.support-fab').click();
  await expect(page.getByRole('heading', { name: 'Daily Utility உதவியாளர்' })).toBeVisible();
  await expect(page.getByText(/வணக்கம்! Daily Utility-க்கு வரவேற்கிறோம்\./)).toBeVisible();
  await expect(page.getByRole('button', { name: 'சேவையைத் தேடு' })).toBeVisible();
});

test('assistant Voice Mode transitions smoothly through center orb states, transcribes, speaks, interrupts, handles permission error, and preserves history', async ({ page }) => {
  await mockCustomerSession(page);
  let chatCount = 0;
  await page.route('**/api/agent/chat', async (route) => {
    chatCount += 1;
    const body = route.request().postDataJSON();
    await new Promise((resolve) => setTimeout(resolve, 180));
    if (chatCount === 1) {
      return route.fulfill({
        json: {
          reply: `Live Plumbing subcategories include Drainage, Pipe Leakage, and Tap & Faucet.`,
          actions: [{ label: 'Browse Plumbing', path: '/services?category=Plumbing' }],
          ai_used: false,
        },
      });
    }
    return route.fulfill({
      json: {
        reply: `Answered follow-up: ${body?.message}`,
        ai_used: false,
      },
    });
  });

  await page.addInitScript(() => {
    window.__voiceState = {
      tracksStopped: 0,
      spokenTexts: [],
      cancelledSpeech: 0,
      instances: [],
      denyMicOnce: false,
    };

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: async () => {
          if (window.__voiceState.denyMicOnce) {
            window.__voiceState.denyMicOnce = false;
            const err = new Error('Permission denied');
            err.name = 'NotAllowedError';
            throw err;
          }
          return {
            getTracks: () => [
              {
                stop: () => {
                  window.__voiceState.tracksStopped += 1;
                },
              },
            ],
          };
        },
      },
    });

    window.SpeechSynthesisUtterance = class {
      constructor(text) {
        this.text = text;
        this.lang = 'en-IN';
        this.onend = null;
        this.onerror = null;
      }
    };
    Object.defineProperty(window, 'speechSynthesis', {
      configurable: true,
      value: {
        speak: (utterance) => {
          window.__voiceState.spokenTexts.push(utterance.text);
          window.__lastUtterance = utterance;
        },
        cancel: () => {
          window.__voiceState.cancelledSpeech += 1;
        },
      },
    });

    window.SpeechRecognition = class {
      constructor() {
        this.lang = 'en-IN';
        this.interimResults = false;
        this.onresult = null;
        this.onerror = null;
        this.onend = null;
        window.__voiceState.instances.push(this);
      }
      start() {}
      stop() {}
      abort() {}
      emitInterim(text) {
        this.onresult?.({ results: [{ isFinal: false, 0: { transcript: text }, length: 1 }] });
      }
      emitFinal(text) {
        this.onresult?.({ results: [{ isFinal: true, 0: { transcript: text }, length: 1 }] });
      }
    };
  });

  await page.goto('/');
  await page.locator('.support-fab').click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();

  await dialog.getByRole('button', { name: 'Start voice input' }).click();
  await expect(dialog.locator('.voice-mode-container')).toBeVisible();
  const orbBox = await dialog.locator('.voice-orb').boundingBox();
  expect(orbBox).not.toBeNull();
  expect(orbBox.width).toBeGreaterThanOrEqual(140);

  // Ready -> Listening
  await expect(dialog.getByRole('heading', { name: 'Listening...' })).toBeVisible();
  await page.evaluate(() => {
    window.__voiceState.instances[0].emitInterim('What plumbing services');
  });
  await expect(dialog.getByText('What plumbing services')).toBeVisible();

  // Final transcript -> Processing -> Responding -> Completed
  await page.evaluate(() => {
    window.__voiceState.instances[0].emitFinal('What plumbing services are available?');
  });
  await expect(dialog.getByRole('heading', { name: 'Understanding your request...' })).toBeVisible();
  await expect(dialog.getByRole('heading', { name: 'Daily Utility Assistant is responding...' })).toBeVisible();
  await expect(dialog.getByText(/Live Plumbing subcategories include Drainage/)).toBeVisible();

  await page.evaluate(() => window.__lastUtterance?.onend?.());
  await expect(dialog.getByRole('heading', { name: 'Response completed' })).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Replay' })).toBeVisible();

  // Replay triggers TTS again, then interrupt by tapping mic to speak again
  await dialog.getByRole('button', { name: 'Replay' }).click();
  await expect(dialog.getByRole('heading', { name: 'Daily Utility Assistant is responding...' })).toBeVisible();
  await dialog.getByRole('button', { name: 'Interrupt and speak' }).click();
  await expect(dialog.getByRole('heading', { name: 'Listening...' })).toBeVisible();

  const speechMeta = await page.evaluate(() => ({
    spokenCount: window.__voiceState.spokenTexts.length,
    cancelled: window.__voiceState.cancelledSpeech,
  }));
  expect(speechMeta.spokenCount).toBe(2);
  expect(speechMeta.cancelled).toBeGreaterThan(0);

  // End Voice returns to text chat with history preserved and microphone tracks stopped
  await dialog.getByRole('button', { name: 'End Voice' }).click();
  await expect(dialog.getByRole('textbox', { name: 'Ask anything' })).toBeVisible();
  await expect(dialog.getByText('What plumbing services are available?')).toBeVisible();
  await expect(dialog.getByText(/Live Plumbing subcategories include Drainage/)).toBeVisible();
  const stoppedCount = await page.evaluate(() => window.__voiceState.tracksStopped);
  expect(stoppedCount).toBeGreaterThan(0);

  // Permission denied shows State F Try Again without breaking text chat
  await page.evaluate(() => {
    window.__voiceState.denyMicOnce = true;
  });
  await dialog.getByRole('button', { name: 'Start voice input' }).click();
  await expect(dialog.getByRole('heading', { name: 'Microphone unavailable' })).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Try Again' })).toBeVisible();
  await dialog.getByRole('button', { name: 'End Voice' }).click();
  await dialog.getByRole('textbox', { name: 'Ask anything' }).fill('Pricing Information');
  await dialog.getByRole('button', { name: 'Send message' }).click();
  await expect(dialog.getByText('Answered follow-up: Pricing Information')).toBeVisible();
});

test('worker Mark as Complete displays Job Completion Success screen with real payment & invoice state', async ({ page }) => {
  const completedIso = '2027-02-18T09:45:00.000Z';
  let statusUpdateCalls = 0;
  let booking = {
    id: 'booking-job-complete-1',
    code: 'WC-CMP-1',
    customer_id: 'customer-1',
    customer: 'Ananya Rao',
    customer_details: { name: 'Ananya Rao', address: '18 Race Course Road, Coimbatore', phone: '+919876543210' },
    worker_id: 'worker-1',
    worker: 'Arjun Worker',
    service: 'AC Service & Repair',
    status: 'in_progress',
    date: '2027-02-18T08:30:00.000Z',
    address: '18 Race Course Road, Coimbatore',
    base_amount: 599,
    service_amount: 599,
    platform_fee_amount: null,
    platform_fee_saved_at: null,
    platform_fee_confirmed: false,
    platform_fee_confirmed_at: null,
    total_payable: 599,
    amount: 599,
    payment_status: 'not_initiated',
    payment_method: null,
    invoice_status: 'not_generated',
    invoice_number: null,
    completed_at: null,
    booking_otp_verified: true,
    events: [
      { event_type: 'status_changed', from_status: 'arrived', to_status: 'in_progress', note: '', created_at: '2027-02-18T09:00:00.000Z' },
    ],
    charges: [],
    location: null,
  };
  let invoice = null;

  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'worker-complete-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({
    json: {
      id: 'worker-1',
      name: 'Arjun Worker',
      role: 'worker',
      worker_profile: { verification_status: 'Approved', is_available: true, category: 'AC & Appliances' },
    },
  }));
  await page.route('**/api/worker/dashboard', (route) => route.fulfill({
    json: {
      jobs: [booking],
      is_available: true,
      verification_status: 'Approved',
      rejection_reason: null,
      earnings_completed: booking.payment_status === 'paid' ? booking.amount : 0,
      average_rating: 4.9,
      review_count: 12,
    },
  }));
  await page.route('**/api/worker/payouts', (route) => route.fulfill({
    json: {
      summary: {
        gross_earnings: 0,
        today_earnings: 0,
        weekly_earnings: 0,
        monthly_earnings: 0,
        commission_rate: 10,
        commission_amount: 0,
        net_earnings: 0,
        paid_out_or_requested: 0,
        eligible_for_payout: 0,
      },
      payouts: [],
    },
  }));
  await page.route('**/api/notifications', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/bookings/booking-job-complete-1', (route) => route.fulfill({ json: booking }));
  await page.route('**/api/bookings/booking-job-complete-1/messages', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/bookings/booking-job-complete-1/status', async (route) => {
    statusUpdateCalls += 1;
    booking = {
      ...booking,
      status: 'completed',
      completed_at: completedIso,
      events: [
        ...booking.events,
        { event_type: 'status_changed', from_status: 'in_progress', to_status: 'completed', note: '', created_at: completedIso },
      ],
    };
    await route.fulfill({ json: booking });
  });
  await page.route('**/api/invoices/booking-job-complete-1', (route) => {
    if (!invoice) return route.fulfill({ status: 404, json: { detail: 'Final invoice is available only after payment is confirmed.' } });
    return route.fulfill({ json: invoice });
  });
  await page.route('**/api/invoices/booking-job-complete-1/platform-fee', async (route) => {
    const fee = route.request().postDataJSON().platform_fee;
    const nowIso = '2027-02-18T09:47:00.000Z';
    booking = {
      ...booking,
      platform_fee_amount: fee,
      platform_fee_saved_at: nowIso,
      platform_fee_confirmed: true,
      platform_fee_confirmed_at: nowIso,
      total_payable: 599 + fee,
      amount: 599 + fee,
      payment_method: 'cash',
      payment_status: 'pending',
    };
    await route.fulfill({ json: { base_amount: 599, platform_fee_amount: fee, total_amount: 599 + fee, invoice_status: 'not_generated' } });
  });
  await page.route('**/api/payments/booking-job-complete-1/cash/receive', async (route) => {
    booking = {
      ...booking,
      payment_status: 'paid',
      payment_method: 'cash',
      invoice_status: 'generated',
      invoice_number: 'INV-CMP-1',
    };
    invoice = {
      invoice_number: 'INV-CMP-1',
      booking_id: 'WC-CMP-1',
      base_amount: 599,
      platform_fee_amount: 120,
      total_amount: 719,
      payment_status: 'paid',
      payment_method: 'cash',
      invoice_status: 'generated',
    };
    await route.fulfill({ json: { payment_status: 'paid', payment_method: 'cash', invoice_status: 'generated', invoice_number: 'INV-CMP-1' } });
  });

  await page.goto('/booking/booking-job-complete-1');
  await page.getByRole('button', { name: 'Mark as Complete' }).click();

  // Dedicated completion success screen with real booking details and unpaid status
  await expect(page).toHaveURL(/\/booking\/booking-job-complete-1\/completed$/);
  const screen = page.getByTestId('job-completion-success');
  await expect(screen).toBeVisible();
  await expect(screen.getByRole('heading', { name: 'Job Completed Successfully!' })).toBeVisible();
  await expect(screen.getByText('The service has been successfully completed. Job details have been updated.')).toBeVisible();
  await expect(screen.getByText('WC-CMP-1')).toBeVisible();
  await expect(screen.getByText('Ananya Rao')).toBeVisible();
  await expect(screen.getByText('AC Service & Repair')).toBeVisible();
  await expect(screen.getByTestId('completion-payment-status')).toHaveText('Payment Pending');
  await expect(screen.getByTestId('completion-invoice-row')).toHaveCount(0);
  expect(statusUpdateCalls).toBe(1);

  // Page reload preserves completion screen without duplicating completion requests
  await page.reload();
  await expect(page.getByTestId('job-completion-success')).toBeVisible();
  await expect(page.getByTestId('completion-payment-status')).toHaveText('Payment Pending');
  expect(statusUpdateCalls).toBe(1);

  // View Job Details lets worker enter Platform Fee and confirm Cash Payment Received
  await page.getByRole('button', { name: 'View Job Details' }).click();
  await expect(page).toHaveURL(/\/booking\/booking-job-complete-1$/);
  await page.getByLabel('Platform Fee (₹)').fill('120');
  await page.getByRole('button', { name: 'Save and Confirm' }).click();
  await page.getByRole('button', { name: 'Payment Received' }).click();
  await page.getByRole('button', { name: 'Confirm Payment Received' }).click();
  await expect(page.getByTestId('final-invoice-details')).toBeVisible();

  // Reopening completion summary reflects real Paid status and generated Invoice Number
  await page.goto('/booking/booking-job-complete-1/completed');
  await expect(page.getByTestId('completion-payment-status')).toHaveText('Paid');
  await expect(page.getByTestId('completion-invoice-row')).toContainText('INV-CMP-1');

  // Back to Dashboard shows Current Requests only and removes job from active requests; Payments tab lists WC-CMP-1
  await page.getByRole('button', { name: 'Back to Dashboard' }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('heading', { name: 'No current requests' })).toBeVisible();
  await expect(page.locator('.worker-earnings-report')).toHaveCount(0);
  await page.goto('/payments');
  await expect(page.getByText('WC-CMP-1')).toBeVisible();
});

test('worker Payments dashboard moves to Payments tab, defaults to Today, persists selected period across navigation, and updates without stale overwrites', async ({ page }, testInfo) => {
  const nowIso = new Date().toISOString();
  const periodPayloads = {
    today: {
      period: 'today',
      period_earnings: 500,
      gross_earnings: 2200,
      today_earnings: 500,
      weekly_earnings: 1200,
      monthly_earnings: 2200,
      commission_rate: 10,
      commission_amount: 50,
      net_earnings: 450,
      paid_out_or_requested: 0,
      eligible_for_payout: 450,
      period_paid_jobs_count: 1,
    },
    week: {
      period: 'week',
      period_earnings: 1200,
      gross_earnings: 2200,
      today_earnings: 500,
      weekly_earnings: 1200,
      monthly_earnings: 2200,
      commission_rate: 10,
      commission_amount: 120,
      net_earnings: 1080,
      paid_out_or_requested: 0,
      eligible_for_payout: 1080,
      period_paid_jobs_count: 2,
    },
    month: {
      period: 'month',
      period_earnings: 2200,
      gross_earnings: 2200,
      today_earnings: 500,
      weekly_earnings: 1200,
      monthly_earnings: 2200,
      commission_rate: 10,
      commission_amount: 220,
      net_earnings: 1980,
      paid_out_or_requested: 0,
      eligible_for_payout: 1980,
      period_paid_jobs_count: 4,
    },
  };
  let monthRequestCount = 0;

  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'worker-payout-toggle-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({
    json: {
      id: 'worker-1',
      name: 'Arjun Worker',
      role: 'worker',
      worker_profile: { verification_status: 'Approved', is_available: true, category: 'Plumbing' },
    },
  }));
  await page.route('**/api/worker/dashboard', (route) => route.fulfill({
    json: {
      jobs: [
        { id: 'paid-today', code: 'WC-T1', service: 'Tap Fix', status: 'completed', payment_status: 'paid', payment_confirmed_at: nowIso, date: nowIso, amount: 500 },
        { id: 'pending-job', code: 'WC-P1', service: 'Pipe Check', status: 'completed', payment_status: 'pending', date: nowIso, amount: 800 },
      ],
      is_available: true,
      verification_status: 'Approved',
      rejection_reason: null,
      earnings_completed: 2200,
      average_rating: 4.8,
      review_count: 10,
    },
  }));
  await page.route('**/api/notifications', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/worker/payouts*', async (route) => {
    const url = new URL(route.request().url());
    const period = url.searchParams.get('period') || 'today';
    if (period === 'month') {
      monthRequestCount += 1;
      if (monthRequestCount === 2) {
        await new Promise((resolve) => setTimeout(resolve, 250));
      }
    }
    await route.fulfill({ json: { summary: periodPayloads[period] || periodPayloads.today, payouts: [] } });
  });

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Current Requests', exact: true })).toBeVisible();
  await expect(page.locator('.worker-earnings-report')).toHaveCount(0);

  const navContainer = testInfo.project.name === 'mobile-chromium' ? page.locator('.bottom-nav') : page.locator('.sidebar');
  await navContainer.getByRole('link', { name: 'Payments' }).click();
  await expect(page).toHaveURL(/\/payments$/);

  const report = page.locator('.worker-earnings-report');
  const toggleGroup = report.getByRole('group', { name: 'Payment summary period' });
  await expect(toggleGroup.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-pressed', 'true');
  await expect(report.getByTestId('metric-verified-earnings')).toContainText('₹500');
  await expect(report.getByTestId('metric-platform-commission')).toContainText('-₹50');
  await expect(report.getByTestId('metric-net-earnings')).toContainText('₹450');
  await expect(report.getByTestId('metric-eligible-payout')).toContainText('₹450');
  await expect(report.getByTestId('period-paid-jobs-count')).toHaveText('1 paid jobs');

  // Switch to This Week
  await toggleGroup.getByRole('button', { name: 'This Week' }).click();
  await expect(toggleGroup.getByRole('button', { name: 'This Week' })).toHaveAttribute('aria-pressed', 'true');
  await expect(report.getByTestId('metric-verified-earnings')).toContainText('₹1,200');
  await expect(report.getByTestId('metric-platform-commission')).toContainText('-₹120');
  await expect(report.getByTestId('metric-net-earnings')).toContainText('₹1,080');
  await expect(report.getByTestId('metric-eligible-payout')).toContainText('₹1,080');
  await expect(report.getByTestId('period-paid-jobs-count')).toHaveText('2 paid jobs');

  // Switch to This Month
  await toggleGroup.getByRole('button', { name: 'This Month' }).click();
  await expect(toggleGroup.getByRole('button', { name: 'This Month' })).toHaveAttribute('aria-pressed', 'true');
  await expect(report.getByTestId('metric-verified-earnings')).toContainText('₹2,200');
  await expect(report.getByTestId('metric-platform-commission')).toContainText('-₹220');
  await expect(report.getByTestId('metric-net-earnings')).toContainText('₹1,980');
  await expect(report.getByTestId('metric-eligible-payout')).toContainText('₹1,980');
  await expect(report.getByTestId('period-paid-jobs-count')).toHaveText('4 paid jobs');

  // Stale response check: trigger delayed This Month, then immediately click Today
  await toggleGroup.getByRole('button', { name: 'This Week' }).click();
  await expect(report.getByTestId('metric-verified-earnings')).toContainText('₹1,200');
  await toggleGroup.getByRole('button', { name: 'This Month' }).click();
  await toggleGroup.getByRole('button', { name: 'Today' }).click();
  await expect(toggleGroup.getByRole('button', { name: 'Today' })).toHaveAttribute('aria-pressed', 'true');
  await expect(report.getByTestId('metric-verified-earnings')).toContainText('₹500');
  await page.waitForTimeout(320);
  await expect(report.getByTestId('metric-verified-earnings')).toContainText('₹500');

  // Single-row horizontal toggle on desktop and mobile with no horizontal overflow
  const toggleLayout = await toggleGroup.evaluate((el) => {
    const buttons = Array.from(el.querySelectorAll('button')).map((b) => b.getBoundingClientRect());
    return {
      firstTop: Math.round(buttons[0]?.top ?? 0),
      lastTop: Math.round(buttons[buttons.length - 1]?.top ?? 0),
      overflow: document.documentElement.scrollWidth > window.innerWidth,
    };
  });
  expect(Math.abs(toggleLayout.firstTop - toggleLayout.lastTop)).toBeLessThanOrEqual(4);
  expect(toggleLayout.overflow).toBe(false);

  // Selected period persists during the session when switching Home -> Payments, and Home stays Current Requests only
  await toggleGroup.getByRole('button', { name: 'This Week' }).click();
  await expect(toggleGroup.getByRole('button', { name: 'This Week' })).toHaveAttribute('aria-pressed', 'true');
  await navContainer.getByRole('link', { name: 'Home' }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.locator('.worker-earnings-report')).toHaveCount(0);
  await navContainer.getByRole('link', { name: 'Payments' }).click();
  await expect(page).toHaveURL(/\/payments$/);
  await expect(report.getByRole('group', { name: 'Payment summary period' }).getByRole('button', { name: 'This Week' })).toHaveAttribute('aria-pressed', 'true');
});

test('customer opens redesigned Professional Profile from booking card with verified status, real stats, reviews, and unverified fallback', async ({ page }) => {
  const verifiedAvatarSvg = 'data:image/svg+xml;utf8,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120"><rect width="120" height="120" fill="#16a99e"/><text x="50%" y="54%" font-size="36" fill="#ffffff" text-anchor="middle">ER</text></svg>',
  );
  const verifiedProfile = {
    id: 'worker-pro-1',
    name: 'Elena Rostova',
    category: 'Senior Housekeeping & Sanitization',
    categories: ['Home Cleaning', 'Kitchen & Bath'],
    skills: 'Deep Cleaning, Kitchen Sanitization',
    bio: 'Six years of residential sanitization and eco-friendly home care across Coimbatore.',
    experience_years: 6,
    location: 'Race Course, Coimbatore',
    working_hours: '08:00-20:00',
    availability: 'Available',
    avatar_url: verifiedAvatarSvg,
    verified: true,
    verification_status: 'Approved',
    background_verified: true,
    id_verified: true,
    admin_approved: true,
    rating: 4.9,
    review_count: 14,
    completed_jobs_count: 310,
    services: [
      { id: 10, name: 'Deep Home Cleaning', category: 'Home Cleaning', base_price: 899 },
    ],
    reviews: [
      {
        id: 'rev-1',
        rating: 5,
        comment: 'Spotless work and punctual arrival.',
        reviewer_name: 'Priya S.',
        created_at: '2026-12-10T10:30:00Z',
      },
    ],
  };
  const pendingProfile = {
    id: 'worker-pending-1',
    name: 'Karan Mehta',
    category: 'Electrical',
    categories: ['Electrical'],
    skills: '',
    bio: '',
    experience_years: 0,
    location: '',
    working_hours: '09:00-18:00',
    availability: 'Available',
    avatar_url: null,
    verified: false,
    verification_status: 'Pending',
    background_verified: false,
    id_verified: false,
    admin_approved: false,
    rating: null,
    review_count: 0,
    completed_jobs_count: 0,
    services: [],
    reviews: [],
  };

  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'cust-pro-profile-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: 'customer-1', name: 'Test Customer', role: 'customer' } }));
  await page.route('**/api/notifications', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/bookings/booking-pro-1', (route) => route.fulfill({
    json: {
      id: 'booking-pro-1',
      code: 'WC-PRO-1',
      customer_id: 'customer-1',
      worker_id: 'worker-pro-1',
      worker: 'Elena Rostova',
      worker_verification_status: 'Approved',
      worker_details: {
        name: 'Elena Rostova',
        category: 'Senior Housekeeping & Sanitization',
        verified: true,
        rating: 4.9,
        review_count: 14,
        phone: '+919876543299',
        avatar_url: verifiedAvatarSvg,
      },
      service: 'Deep Home Cleaning',
      category: 'Home Cleaning',
      status: 'accepted',
      date: '2027-01-20T10:30:00Z',
      address: '42 Race Course, Coimbatore',
      amount: 899,
      events: [],
      charges: [],
      location: null,
    },
  }));
  await page.route('**/api/bookings/booking-pro-1/messages', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/workers/worker-pro-1/profile', (route) => route.fulfill({ json: verifiedProfile }));
  await page.route('**/api/workers/worker-pending-1/profile', (route) => route.fulfill({ json: pendingProfile }));

  await page.goto('/booking/booking-pro-1');
  await page.getByRole('link', { name: 'View Profile' }).click();
  await expect(page).toHaveURL(/\/workers\/worker-pro-1$/);

  const proPage = page.getByTestId('professional-profile-page');
  await expect(proPage.getByRole('heading', { name: 'Professional Profile', level: 1 })).toBeVisible();
  await expect(proPage.getByRole('heading', { name: 'Elena Rostova', level: 2 })).toBeVisible();
  await expect(proPage.getByTestId('pro-verified-checkmark')).toBeVisible();
  await expect(proPage.getByTestId('pro-verification-badge')).toHaveText('Background & ID Verified');
  await expect(proPage.locator('.pro-profile-photo')).toHaveAttribute('src', verifiedAvatarSvg);

  await expect(proPage.getByTestId('pro-stat-rating')).toContainText('4.9');
  await expect(proPage.getByTestId('pro-stat-rating')).toContainText('(14)');
  await expect(proPage.getByTestId('pro-stat-jobs')).toContainText('310');
  await expect(proPage.getByTestId('pro-stat-experience')).toContainText('6 yrs');
  await expect(proPage.getByText('Six years of residential sanitization')).toBeVisible();
  await expect(proPage.getByText('Spotless work and punctual arrival.')).toBeVisible();
  await expect(proPage.getByText('+919876543299')).toHaveCount(0);

  // Single-row stats cards & zero horizontal overflow on desktop/mobile
  const layoutCheck = await proPage.locator('.pro-stats-row').evaluate((el) => {
    const boxes = Array.from(el.children).map((c) => c.getBoundingClientRect());
    return {
      sameRow: boxes.length === 3 && Math.abs(boxes[0].top - boxes[2].top) <= 4,
      overflow: document.documentElement.scrollWidth > window.innerWidth,
    };
  });
  expect(layoutCheck.sameRow).toBe(true);
  expect(layoutCheck.overflow).toBe(false);

  // Unverified worker with no avatar, no reviews, no experience shows honest fallbacks & NO verified badge
  await page.goto('/workers/worker-pending-1');
  await expect(proPage.getByRole('heading', { name: 'Karan Mehta', level: 2 })).toBeVisible();
  await expect(proPage.getByTestId('pro-verified-checkmark')).toHaveCount(0);
  await expect(proPage.getByTestId('pro-verification-badge')).toHaveText('Verification Pending');
  await expect(proPage.getByTestId('pro-avatar-fallback')).toBeVisible();
  await expect(proPage.getByTestId('pro-stat-rating')).toContainText('No ratings yet');
  await expect(proPage.getByTestId('pro-stat-jobs')).toContainText('0');
  await expect(proPage.getByTestId('pro-stat-experience')).toContainText('Not specified');
  await expect(proPage.getByTestId('pro-customer-reviews')).toContainText('No customer reviews yet.');
});

test('mobile Sign In and Registration hide decorative hero illustration cleanly while preserving desktop split layout', async ({ page }, testInfo) => {
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: { test_logins_enabled: true } }));
  const isMobile = testInfo.project.name === 'mobile-chromium';

  await page.goto('/login');
  await expect(page.getByText('WELCOME BACK')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Sign in with OTP' })).toBeVisible();
  await expect(page.getByRole('button', { name: /Send OTP/ })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Create an account' })).toBeVisible();

  if (isMobile) {
    await expect(page.locator('.auth-layout.register-split .auth-art')).toBeHidden();
    await expect(page.locator('.auth-layout.register-split .auth-illustration')).toBeHidden();
    const loginOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(loginOverflow).toBe(false);

    // Also verify smaller 360px phone width
    await page.setViewportSize({ width: 360, height: 740 });
    await page.goto('/register');
    await expect(page.locator('.auth-layout.register-split .auth-art')).toBeHidden();
    await expect(page.locator('.auth-layout.register-split .auth-illustration')).toBeHidden();
    await expect(page.getByRole('heading', { name: 'How will you use Daily Utility?' })).toBeVisible();
    await expect(page.getByRole('radio', { name: /I need home services/ })).toBeVisible();
    await expect(page.getByRole('radio', { name: /I’m a professional/ })).toBeVisible();
    await expect(page.getByRole('button', { name: /Send Verification Code/ })).toBeVisible();
    const regOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(regOverflow).toBe(false);
  } else {
    await expect(page.locator('.auth-layout.register-split .auth-art')).toBeVisible();
    await expect(page.locator('.auth-layout.register-split .auth-illustration')).toBeVisible();
    await page.goto('/register');
    await expect(page.locator('.auth-layout.register-split .auth-art')).toBeVisible();
    await expect(page.locator('.auth-layout.register-split .auth-illustration')).toBeVisible();
    const artBox = await page.locator('.auth-layout.register-split .auth-illustration').boundingBox();
    expect(artBox).not.toBeNull();
    expect(artBox.width).toBeGreaterThan(150);
  }
});

test('worker dashboard mobile header shows Location, centered Available toggle, and Notification in one row while preserving desktop header', async ({ page }, testInfo) => {
  let available = false;
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'worker-header-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({
    json: {
      id: 'worker-hdr-1',
      name: 'Arjun Worker',
      role: 'worker',
      worker_profile: { verification_status: 'Approved', is_available: available, category: 'Plumbing' },
    },
  }));
  await page.route('**/api/worker/dashboard', (route) => route.fulfill({
    json: {
      jobs: [],
      is_available: available,
      verification_status: 'Approved',
      rejection_reason: null,
      earnings_completed: 0,
      average_rating: 4.8,
      review_count: 5,
    },
  }));
  await page.route('**/api/worker/availability', async (route) => {
    available = route.request().postDataJSON().is_available;
    await route.fulfill({ json: { is_available: available } });
  });
  await page.route('**/api/worker/payouts*', (route) => route.fulfill({
    json: {
      summary: {
        period: 'today',
        period_earnings: 0,
        gross_earnings: 0,
        today_earnings: 0,
        weekly_earnings: 0,
        monthly_earnings: 0,
        commission_rate: 10,
        commission_amount: 0,
        net_earnings: 0,
        paid_out_or_requested: 0,
        eligible_for_payout: 0,
        period_paid_jobs_count: 0,
      },
      payouts: [],
    },
  }));
  await page.route('**/api/notifications', (route) => route.fulfill({
    json: [{ id: 'n-1', title: 'New job', message: 'Check requests', created_at: new Date().toISOString(), read: false }],
  }));

  await page.goto('/');
  const header = page.locator('header.topbar');
  await expect(header).toBeVisible();

  if (testInfo.project.name === 'mobile-chromium') {
    await expect(header.locator('.language-toggle')).toHaveCount(0);
    await expect(header.locator('.theme-toggle')).toHaveCount(0);
    await expect(header.locator('.top-avatar')).toHaveCount(0);
    await expect(header.locator('.topbar-left')).toBeHidden();

    const locBtn = header.locator('.location-chip');
    const availSwitch = header.locator('.worker-mobile-header-center').getByRole('switch', { name: 'Available' });
    const notifBtn = header.locator('.topbar-notifications-btn');

    await expect(locBtn).toBeVisible();
    await expect(availSwitch).toBeVisible();
    await expect(notifBtn).toBeVisible();

    const boxes = await Promise.all([locBtn.boundingBox(), header.locator('.worker-mobile-header-center').boundingBox(), notifBtn.boundingBox()]);
    expect(boxes[0] && boxes[1] && boxes[2]).toBeTruthy();
    expect(Math.abs((boxes[0].y + boxes[0].height / 2) - (boxes[1].y + boxes[1].height / 2))).toBeLessThanOrEqual(8);
    expect(Math.abs((boxes[1].y + boxes[1].height / 2) - (boxes[2].y + boxes[2].height / 2))).toBeLessThanOrEqual(8);
    expect(boxes[0].x + boxes[0].width).toBeLessThan(boxes[1].x);
    expect(boxes[1].x + boxes[1].width).toBeLessThan(boxes[2].x);

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(overflow).toBe(false);

    // Toggling Available in mobile header persists via API
    await availSwitch.click();
    await expect(availSwitch).toBeChecked();

    // Clicking Notification navigates cleanly to Notifications
    await notifBtn.click();
    await expect(page).toHaveURL(/\/notifications$/);
  } else {
    await expect(header.locator('.language-toggle')).toHaveCount(0);
    await expect(header.locator('.theme-toggle')).toHaveCount(0);
    await expect(header.locator('.top-avatar')).toHaveCount(0);
    await expect(header.locator('.location-chip')).toBeVisible();
    await expect(header.locator('.topbar-notifications-btn')).toBeVisible();
    await expect(header.locator('.worker-mobile-header-center')).toBeHidden();
    await expect(page.locator('.worker-top-bar').getByRole('switch', { name: 'Available' })).toBeVisible();
  }
});

test('Language, Theme, and Profile controls are removed from all top headers across Customer, Worker, and Admin pages while Settings & Profile remain intact', async ({ page }, testInfo) => {
  let currentRole = 'customer';
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'global-header-token'));
  await page.route('**/api/auth/me', (route) => route.fulfill({
    json: {
      id: `${currentRole}-1`,
      name: `Test ${currentRole}`,
      role: currentRole,
      ...(currentRole === 'worker' ? { worker_profile: { verification_status: 'Approved', is_available: true, category: 'Plumbing' } } : {}),
    },
  }));
  await page.route('**/api/categories', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/services*', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/bookings*', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/notifications', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/worker/dashboard', (route) => route.fulfill({
    json: { jobs: [], is_available: true, verification_status: 'Approved', earnings_completed: 0, average_rating: null, review_count: 0 },
  }));
  await page.route('**/api/worker/payouts*', (route) => route.fulfill({
    json: {
      summary: { period: 'today', period_earnings: 0, gross_earnings: 0, today_earnings: 0, weekly_earnings: 0, monthly_earnings: 0, commission_rate: 10, commission_amount: 0, net_earnings: 0, paid_out_or_requested: 0, eligible_for_payout: 0, period_paid_jobs_count: 0 },
      payouts: [],
    },
  }));
  await page.route('**/api/worker/documents', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/agency/dashboard', (route) => route.fulfill({
    json: { workers_total: 2, workers_pending: 1, bookings_total: 3, bookings_pending: 1, completed_total: 2, revenue_paid: 900 },
  }));
  await page.route('**/api/agency/workers', (route) => route.fulfill({ json: [] }));

  const assertCleanTopHeader = async () => {
    const topbar = page.locator('header.topbar');
    await expect(topbar).toBeVisible();
    await expect(topbar.locator('.language-toggle')).toHaveCount(0);
    await expect(topbar.locator('.theme-toggle')).toHaveCount(0);
    await expect(topbar.locator('.top-avatar')).toHaveCount(0);
    await expect(topbar.locator('.topbar-notifications-btn')).toBeVisible();
    const hasOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(hasOverflow).toBe(false);
  };

  // Customer routes
  for (const path of ['/', '/services', '/bookings', '/notifications', '/profile', '/settings']) {
    await page.goto(path);
    await assertCleanTopHeader();
  }

  // Settings theme + language still work & Profile accessible via bottom nav / sidebar
  await page.goto('/settings');
  await page.getByRole('button', { name: 'Dark', exact: true }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.locator('.segmented').nth(1).getByRole('button', { name: 'Tamil', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'அமைப்புகள்' })).toBeVisible();
  await page.locator('.segmented').nth(1).locator('button').first().click();
  await page.locator('.segmented').nth(0).locator('button').first().click();

  const navRoot = testInfo.project.name === 'mobile-chromium' ? page.locator('.bottom-nav') : page.locator('.sidebar');
  await navRoot.getByRole('link', { name: 'Profile' }).click();
  await expect(page).toHaveURL(/\/profile$/);
  await expect(page.getByRole('heading', { name: 'My profile' })).toBeVisible();

  // Worker routes
  currentRole = 'worker';
  for (const path of ['/', '/payments', '/bookings', '/notifications', '/profile']) {
    await page.goto(path);
    await assertCleanTopHeader();
  }

  // Admin (agency) routes
  currentRole = 'agency';
  for (const path of ['/', '/workers', '/bookings', '/notifications', '/profile']) {
    await page.goto(path);
    await assertCleanTopHeader();
  }
});

test('support assistant preserves thread_id across turns and supports pending booking confirmation', async ({ page }) => {
  const chatPayloads = [];
  let confirmCalls = 0;
  await page.addInitScript(() => localStorage.setItem('worker-connect.access-token', 'test-token'));
  await page.route('**/api/auth/me', async (route) => route.fulfill({ json: {
    id: 'customer-1',
    name: 'Test Customer',
    role: 'customer',
    email: 'customer@example.test',
  } }));
  await page.route('**/api/notifications', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/categories', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/campaigns', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/bookings*', async (route) => route.fulfill({ json: [] }));
  await page.route('**/api/agent/chat', async (route) => {
    const body = route.request().postDataJSON();
    chatPayloads.push(body);
    if (chatPayloads.length === 1) {
      return route.fulfill({ json: {
        thread_id: 'thr-e2e-1',
        status: 'completed',
        reply: 'Which service would you like to book?',
        ai_used: true,
      } });
    }
    return route.fulfill({ json: {
      thread_id: 'thr-e2e-1',
      status: 'awaiting_confirmation',
      reply: 'Please confirm before I proceed: Create booking for Pipe fix.',
      pending_action: {
        action_id: 'act-e2e-1',
        tool_name: 'create_booking',
        summary: 'Create booking for Pipe fix',
      },
      ai_used: true,
    } });
  });
  await page.route('**/api/agent/confirm', async (route) => {
    confirmCalls += 1;
    const body = route.request().postDataJSON();
    expect(body).toMatchObject({
      thread_id: 'thr-e2e-1',
      action_id: 'act-e2e-1',
      decision: 'approve',
    });
    if (confirmCalls === 1) {
      return route.fulfill({ status: 503, json: { detail: 'MCP temporarily unavailable' } });
    }
    return route.fulfill({ json: {
      thread_id: 'thr-e2e-1',
      status: 'completed',
      reply: 'Your booking WC-261222-E2E is confirmed.',
    } });
  });

  await page.goto('/');
  await page.locator('.support-fab').click();
  await expect(page.getByRole('dialog')).toBeVisible();

  await page.getByLabel('Ask anything').fill('Hello');
  await page.getByRole('button', { name: 'Send message' }).click();
  await expect(page.getByText('Which service would you like to book?')).toBeVisible();
  expect(chatPayloads[0].thread_id).toBeUndefined();

  await page.getByLabel('Ask anything').fill('Book pipe fix tomorrow');
  await page.getByRole('button', { name: 'Send message' }).click();
  await expect(page.getByText('Please confirm before I proceed: Create booking for Pipe fix.')).toBeVisible();
  expect(chatPayloads[1].thread_id).toBe('thr-e2e-1');

  // First click hits 503 -> pending action Confirm button remains available for retry
  await page.getByRole('dialog').getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('dialog').getByRole('button', { name: 'Confirm', exact: true })).toBeVisible();

  // Retry succeeds -> booking confirmed
  await page.getByRole('dialog').getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByText('Your booking WC-261222-E2E is confirmed.')).toBeVisible();
  await expect(page.getByRole('dialog').getByRole('button', { name: 'Confirm', exact: true })).toHaveCount(0);
});
