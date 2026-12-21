# API v1 feature routers

`router.py` composes the feature routers and is the only versioned router imported by `app/main.py`.

Each feature owns its route declarations:

- `auth/router.py` — login, registration, OTP, and current account.
- `services/router.py` and `ai/router.py` — service catalog, verified professionals, the Coimbatore sample-provider directory, AI search, and chat. `/api/ai/chat` invokes the LangGraph workflow when an AI model is configured and retains the non-AI support fallback otherwise.
- `bookings/router.py` — scheduled and instant bookings, worker offers and acceptance, request withdrawal, worker cancellation/reassignment, status, live location, and additional charges.
- `invoices/router.py` — invoice details and PDF output.
- `workers/router.py` and `agency/router.py` — dashboards, private worker-document upload/review/deletion, approvals, service catalog and account management, audit logs, booking assignment, and agency analytics.
- `notifications/router.py`, `profile/router.py`, and `system/router.py` — notifications (list, individual/all read state), profile/address/review operations, and health.
- `shared.py` — shared data mapping, notification, booking, seed, and OTP helpers used by feature routes.

The existing HTTP paths remain under `/api` for frontend compatibility. The `v1` directory is the API code version boundary.

Customers manage manual addresses and optional GPS pins through `/api/addresses`. Workers manage their service-area text through `/api/profile` and their separate private GPS pin through worker-authenticated `GET`, `PUT`, and `DELETE /api/profile/worker-location` routes. Worker profile coordinates are not included in public professional listings.

`GET /api/services` can filter approved-worker services by `location` text or by a `latitude` and `longitude` pair (workers within 25 km are included). `POST /api/bookings` accepts `booking_type` (`scheduled` or `instant`), a future `scheduled_at` for scheduled bookings, and optional service coordinates. `PATCH /api/worker/availability` updates an approved worker's Online/Offline state; `GET /api/worker/dashboard` returns pending offers only while the worker is online, plus assigned work. Both scheduled and instant requests are offered only to active, approved, online workers whose service categories match the requested service. The first accepted offer withdraws competing requests and their notifications. A worker can cancel an accepted booking before travel; the customer is notified and the request is reoffered to eligible professionals.

Agency-managed services include `is_free`. Free service bookings are invoiced with a `free` payment status and are not eligible for Razorpay orders.

Customers can read `GET /api/bookings/{booking_id}/review` to check for an existing review and submit `POST /api/bookings/{booking_id}/review` once the booking is completed or closed. Reviews are restricted to the booking customer, and each booking accepts one review.

During an in-progress job, the assigned worker can submit itemized extra charges through `POST /api/bookings/{booking_id}/charges`. The booking customer decides each pending request through `PATCH /api/charges/{charge_id}/decision`; rejected or pending requests are excluded from the final invoice total.

Customers may reschedule pending or agency-assigned bookings with `PATCH /api/bookings/{booking_id}/reschedule`, or cancel pending, assigned, and accepted bookings before travel with `POST /api/bookings/{booking_id}/customer-cancel`. Both actions require a reason and currently return a zero fee. These operations are restricted to the booking customer; rescheduling withdraws old offers and sends the updated request to matching online workers. Invoice responses and PDFs include the ₹0 platform-fee line and payment/refund status.

`GET /api/worker/dashboard` includes each job's payment status so the worker workspace can produce weekly/monthly CSVs from completed, paid bookings only. Booking event timestamps record the work-start and completion transitions; booking details also expose customer instructions and the assigned worker's verification status.

Worker documents are only served by authenticated worker-owner or agency routes; they are not mounted as static files. Uploads are limited to PDF/JPG/PNG and 5 MB. Configure `UPLOAD_DIR` to a private, encrypted persistent volume in production, and set an organizational retention policy; the application does not currently delete documents automatically.

Completed customer invoices offer cash confirmation and Razorpay checkout. `POST /api/payments/{booking_id}/cash/confirm` records payment only after the customer confirms cash was handed to the professional. Online checkout requires `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` in the backend environment. `POST /api/payments/orders/{booking_id}` creates or reuses the customer's INR order; `POST /api/payments/verify` verifies the checkout signature without treating the browser callback as proof of payment; `GET /api/payments/{booking_id}` reports status; and `POST /api/payments/razorpay/webhook` validates Razorpay's signature against the raw body before marking an online invoice paid. Worker job completion alone never records payment. Configure webhooks for `payment.captured`, `refund.created`, `refund.processed`, and `refund.failed` at that API URL. Agency users can initiate full or partial online refunds through `POST /api/payments/{booking_id}/refunds`; each request requires an `Idempotency-Key`, is capped at the remaining captured balance, and is reflected in the invoice only after provider confirmation. Use test credentials first. Live keys are rejected unless `RAZORPAY_LIVE_PAYMENTS_ENABLED=true`; keep all credentials server-side. Customer cancellation/reschedule eligibility and automatic refund policies remain unimplemented.
