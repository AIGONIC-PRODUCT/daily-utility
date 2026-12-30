# GitHub Secrets & Variables Setup — Daily Utility Android CI/CD

Configure these under **Repository Settings → Secrets and variables → Actions**.

> **Important**: `build-android-release` reads **repository-level** variables and secrets (not environment-scoped secrets). `deploy-play-production` uses the **`production`** GitHub Environment for required manual reviewer approval.

## Required Repository Variables

| Name | Location | Example Format |
| --- | --- | --- |
| `VITE_API_URL` | Actions → Variables (or Secrets) | `https://<your-production-backend-domain>/api` |

Must be a public HTTPS URL ending in `/api`. Localhost, private IPs, and placeholder domains are rejected.

## Required Android Signing Secrets

| Secret Name | Description |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | Base64-encoded contents of your existing release `.jks` keystore |
| `ANDROID_KEYSTORE_PASSWORD` | Store password for the release keystore |
| `ANDROID_KEY_ALIAS` | Key alias inside the release keystore |
| `ANDROID_KEY_PASSWORD` | Password for that key alias |

### Encoding an Existing Keystore (Never Commit the Output)

**PowerShell (Windows):**
```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("path\to\release.jks")) | Set-Clipboard
```

**macOS / Linux:**
```bash
base64 -w 0 path/to/release.jks
```

Preserve the existing Play Store signing identity. Do **not** generate a replacement keystore if the app is already registered on Google Play without using Play App Signing key reset procedures.

## Optional Google Play Deployment Secret

| Secret Name | Description |
| --- | --- |
| `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` | Raw JSON key contents of the authorized Google Play Developer API service account |

When unset, the pipeline still builds, signs, validates, uploads artifacts, and creates GitHub Releases; `deploy-play-internal` cleanly skips with a notice.

## Production Approval Environment

1. Go to **Settings → Environments → New environment**.
2. Name it `production`.
3. Enable **Required reviewers** and add release approvers.
4. When deploying to Production via **Actions → Android Release & Update Pipeline → Run workflow**:
   - Select `deploy_target: production`.
   - Enter `confirm_production: DEPLOY_PRODUCTION`.
   - Approve the pending deployment gate in GitHub Actions.

## Security Hygiene Notice

- Never commit `.jks`, `.keystore`, `keystore.properties`, `keystore.txt`, or service-account JSON files.
- `.gitignore` excludes `*.jks`, `*.keystore`, `keystore.txt`, and `android/keystore.properties`.
- Pre-existing tracked files `keystore.txt` and `release-keystore.jks` were left untouched to preserve history and signing identity; plan keystore rotation and history cleanup if the repository is shared or public.
