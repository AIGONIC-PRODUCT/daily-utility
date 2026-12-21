# Daily Utility Mobile (Expo Go)

This workspace contains the React Native Expo Go app for the Daily Utility FastAPI service. The web dashboard is in `frontend/`.

## Run on a phone with Expo Go

1. Install Expo Go from the Play Store or App Store. Connect the phone and development computer to the same Wi-Fi network.
2. Copy `.env.example` to `.env.local` and set `EXPO_PUBLIC_API_URL` to the computer's Wi-Fi IPv4 address plus `/api` (for example `http://192.168.1.10:8000/api`). Do not use `localhost` on a physical phone.
3. Start PostgreSQL and FastAPI from the project root with `docker compose up --build`, or run FastAPI with `--host 0.0.0.0` and an available database.
4. From the monorepo root, run `npm install`, then `npm run mobile`. Scan the terminal QR code from Expo Go.

This checkout has a local `.env.local` using the development Wi-Fi address detected during setup. Update it when the computer changes networks. Expo Go provides a live development preview; store distribution needs an EAS build and an Expo account.

## Mobile flows

- Login uses email and password without a separate agency login. Agency credentials are recognized by the API; customer/worker password login is restricted to explicitly enabled development accounts. Regular customer/worker sign-in uses mobile OTP.
- Registration collects personal details first, then asks whether the account is for a customer or worker, then verifies the mobile number.
- Customer discovery, AI search, bookings, worker job status, agency operations, and AI support with text-to-speech use the shared API.
- The LangGraph workflow lives in `backend/app/support_graph.py`; the FastAPI support endpoint has not been switched to this workflow.
