# Daily Utility overall architecture

## System shape

```mermaid
flowchart LR
    User[Customer / Worker / Agency] --> Android[Android app: Capacitor WebView]
    Android --> FE[React + TypeScript frontend]
    FE -->|HTTPS REST / WebSocket| API[FastAPI backend]
    API -->|AI conversation gateway| BOW[BOW agent]
    BOW -->|authenticated tool calls| MCP[MCP tool server]
    MCP -->|REST proxy| API
    API --> DB[(PostgreSQL)]
    BOW --> DB
    MCP --> DB
    API --> Redis[(Redis cache / job queue)]
    Worker[ARQ worker] --> Redis
    Worker --> DB
```

The frontend is built into Android with Capacitor. Backend, BOW, MCP, PostgreSQL, Redis, and the ARQ worker are separate server-side processes. The Android CI workflow only builds and releases the Android APK; it does not launch or deploy those services.

## Responsibilities

| Component | Responsibility | Source |
| --- | --- | --- |
| Frontend | Customer, worker, and agency UI; booking and account flows | `frontend/` |
| Backend | Authentication, marketplace API, booking/payment workflows, realtime, and file access | `backend/` |
| PostgreSQL | Durable application records and BOW agent state | migrations in `backend/migrations/` and `bow/` |
| BOW | Voice/text assistant orchestration and confirmation flow | `bow/` |
| MCP | Authenticated tools used by BOW to read catalog data and call backend actions | `mcp/` |
| Android wrapper | Packages the frontend web build as `aigonicai.com` | `android/`, `capacitor.config.ts` |

## Android release path

Push to `main` or `master` runs `.github/workflows/android-release.yml`. It builds the frontend, syncs Capacitor, builds a signed release APK, checks package/version/signature metadata, uploads workflow artifacts, and creates a versioned GitHub Release. `versionName` is `1.0.<github.run_number>`; `versionCode` is `github.run_number`. No AAB or Play Store upload is produced.

Required Actions configuration:

- Variable: `VITE_API_URL`, a public HTTPS backend URL ending in `/api`.
- Secrets: `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`.

The API URL is compiled into the frontend bundle. Changing it requires another Android build. GitHub provides source-code ZIP and tar.gz archives for a release; Git push itself sends repository commits, not a ZIP file.

## Environment ownership

`frontend/.env.example` is for local Vite builds; Android CI gets `VITE_API_URL` from GitHub Actions Variables. Backend, BOW, and MCP each have their own `.env.example`. The root `.env.example` only supplies shared Docker Compose settings such as PostgreSQL connectivity and shared service credentials.
