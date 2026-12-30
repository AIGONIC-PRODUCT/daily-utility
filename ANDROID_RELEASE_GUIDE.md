# Android Release Guide — Daily Utility

Daily Utility packages its React + Vite web application inside **Capacitor 9.2.0** (`capacitor.config.ts`) with application ID **`aigonicai.com`**.

## Pipeline Overview

Workflow: `.github/workflows/android-release.yml`

- **Triggers**:
  - Push to `main` or `master` → builds, signs, validates, and uploads artifacts (`Daily-Utility-android-v1.0.<run_number>`).
  - Push of a version tag (`v*`, e.g. `v1.0.0`, `v1.0.1`, `v1.1.0`) → builds, signs, validates, uploads artifacts, **publishes a GitHub Release**, and uploads the AAB to Google Play **Internal Testing** (if `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` is configured).
  - Manual `workflow_dispatch` → supports optional `version_name`, `version_code`, `api_url`, `publish_release`, `deploy_target` (`internal` default, `none`, `production`), and `confirm_production`.

## Build Outputs

Every successful run produces and validates:
- `Daily-Utility-release.apk` (signed, minified, resource-shrunk release APK)
- `Daily-Utility-release.apk.sha256`
- `Daily-Utility-release.aab` (signed Android App Bundle for Google Play)
- `Daily-Utility-release.aab.sha256`
- `version.json` (appId, versionCode, versionName, checksums, release download URL)

All signing checks verify non-debug certificates (`apksigner verify --verbose --print-certs`), exact package ID (`aigonicai.com`), matching `versionCode`/`versionName` (`aapt2 dump badging`), and strict JAR signing (`jarsigner -verify -strict`).

## Creating a Tagged Release

```bash
git checkout main
git pull --ff-only origin main
git tag -a v1.0.0 -m "Release v1.0.0"
git push origin v1.0.0
```

## Version Management

- `versionName`: Taken from `inputs.version_name`, then tag name without `v`, else `1.0.<github.run_number>`. Must match semantic versioning (`MAJOR.MINOR.PATCH`).
- `versionCode`: Taken from `inputs.version_code`, else `github.run_number`. Strictly positive integer (`1`–`2100000000`). Because `github.run_number` increments on every run, CI avoids duplicate version codes automatically.

## Downloading Artifacts

- **From any CI run**: Actions → **Android Release & Update Pipeline** → select run → **Artifacts** → `Daily-Utility-android-v<version>`.
- **From a tagged release**: Repository → **Releases** → `Daily Utility v<version>` → download `Daily-Utility-release.apk` or `Daily-Utility-release.aab`.

## Technical Stack

| Component | Configured Version |
| --- | --- |
| Capacitor | `9.2.0` |
| Application ID | `aigonicai.com` |
| Gradle Wrapper | `9.8.2` |
| Android Gradle Plugin | `9.4.1` |
| Java (CI) | Temurin `21` |
| Node.js (CI) | `24` |
| minSdk / targetSdk / compileSdk | `26` / `37` / `37` |
