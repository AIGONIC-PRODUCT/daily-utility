# Daily Utility

Daily Utility is a service-booking application. The Android app packages the React frontend with Capacitor. Backend, BOW, MCP, and PostgreSQL are server-side components and are not started or deployed by the Android release workflow.

## Technical documents

- [Overall architecture](docs/ARCHITECTURE.md)
- [Frontend](docs/FRONTEND.md)
- [Backend](docs/BACKEND.md)
- [Database](docs/DATABASE.md)
- [BOW](docs/BOW_TECHNICAL_DOCUMENT.md)
- [MCP](docs/MCP_TECHNICAL_DOCUMENT.md)

## Android release

A push to `main` or `master` builds a signed APK and publishes it as a versioned GitHub Release. Version name is `1.0.<run number>` and version code is the run number. The workflow needs the repository variable `VITE_API_URL` and these repository secrets: `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, and `ANDROID_KEY_PASSWORD`.

The workflow does not build an AAB, upload to Google Play, or start/deploy backend services. GitHub provides source-code ZIP and tar.gz downloads for each release automatically.

## Environment files

- `frontend/.env.example` — local frontend API/proxy and optional map settings. Android CI reads `VITE_API_URL` from GitHub Actions Variables.
- `backend/.env.example` — backend database, auth, and optional SMS/payment/storage integrations.
- `bow/.env.example` — BOW model, backend/MCP URLs, shared auth, and database settings.
- `mcp/.env.example` — MCP server, backend URL, shared auth, and read-only database settings.
- Root `.env.example` — values shared by the optional server-side Docker Compose stack, mainly PostgreSQL and service auth. The root `.env` is absent from this checkout; copy the example and replace placeholders before using Compose.

The existing component `.env` files are ignored local files. Their values are not part of Git; keep them on the machine where those services run.
