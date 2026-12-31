# Frontend technical document

## Stack and entry points

- React 18, TypeScript, Vite, React Router, TanStack Query, Zustand, and i18next.
- Web entry: `frontend/index.html` → `frontend/src/main.tsx` → `frontend/src/App.tsx`.
- Android packaging: Capacitor reads `frontend/dist` as configured in `capacitor.config.ts`.
- Languages: English, Tamil, and Hindi under `frontend/locales/`.

## Main responsibilities

`App.tsx` wires authentication, customer service discovery and bookings, worker jobs and payouts, agency operations, profile/settings, notifications, and support assistant UI. Feature API calls are centralized in `frontend/src/services/api.ts`; React Query handles server state, while Zustand feature stores hold client state such as auth, cart, location, UI, and theme.

## Build and release

`npm run build` generates design-token CSS, type-checks TypeScript, and creates the Vite bundle. The Android release workflow runs `npm run android:sync`, which builds the frontend and syncs Capacitor, then builds a signed release APK. The backend URL is supplied through `VITE_API_URL` at build time and must be a public HTTPS `/api` endpoint.

## Android runtime

The APK contains the frontend and Capacitor Android shell. It calls the separately hosted backend and BOW endpoints; building the APK does not package or start those servers. App ID is `aigonicai.com`; app display name and permissions are configured in `capacitor.config.ts` and `android/app/src/main/`.
