# Android Release Guide — Daily Utility

Daily Utility packages its React + Vite web application inside **Capacitor 9.2.0** (`capacitor.config.ts`) with application ID **`aigonicai.com`**.

## Pipeline Overview

Workflow: `.github/workflows/android-release.yml`

- **Triggers**:
  - Push to `main` or `master` → builds, signs, validates, and uploads artifacts (`Daily-Utility-android-v1.0.<run_number>`).
  - Push of a version tag (`v*`, e.g. `v1.0.0`, `v1.0.1`, `v1.1.0`) → builds, signs, validates, uploads artifacts, **publishes a GitHub Release**, and uploads the AAB to Google Play **Internal Testing** (if `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` is configured).
  - Manual `workflow_dispatch` → supports optional `version_name`, `version_code`, `api_url`, `publish_release`, `deploy_target` (`internal` default, `none`, `production`), and `confirm_production`.

## Build Outputs

Every successful run produces and validates version-specific release assets (for example, when releasing `v1.0.0`):
- `Daily-Utility-v1.0.0.apk` (signed, minified, resource-shrunk release APK)
- `Daily-Utility-v1.0.0.apk.sha256`
- `Daily-Utility-v1.0.0.aab` (signed Android App Bundle for Google Play)
- `Daily-Utility-v1.0.0.aab.sha256`
- `version.json` (appId, versionCode, versionName, checksums, release download URL)

All signing checks verify non-debug certificates (`apksigner verify --verbose --print-certs`), exact package ID (`aigonicai.com`), matching `versionCode`/`versionName` (`aapt2 dump badging`), and strict JAR signing (`jarsigner -verify -strict`).

## Creating a Versioned GitHub Release

Use semantic version tags (`v1.0.0`, `v1.0.1`, `v1.1.0`, `v2.0.0`):

```bash
git checkout main
git pull --ff-only origin main
git tag -a v1.0.0 -m "Daily Utility v1.0.0"
git push origin v1.0.0
```

For subsequent releases:

```bash
git tag -a v1.0.1 -m "Daily Utility v1.0.1"
git push origin v1.0.1
```

Each new tag:
1. Builds, signs, and validates the APK and AAB.
2. Publishes a **new** GitHub Release (`generate_release_notes: true` compares commits since the previous release).
3. Marks stable releases (`v1.0.0`, `v1.0.1`, `v1.1.0`, `v2.0.0`) as **Latest** (prereleases such as `v1.1.0-beta.1` are marked `prerelease: true` and not Latest).
4. **Never overwrites or deletes previous releases** — duplicate tags or existing releases fail the pipeline loudly.
5. Triggers Google Play **Internal Testing** upload if `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` is configured (Production never runs automatically).

## Manual Dispatch Release

Go to **Actions → Android Release & Update Pipeline → Run workflow** and optionally set:
- `version_name`: e.g. `1.0.1` (must not already exist as a Git tag or GitHub Release when `publish_release` is checked).
- `version_code`: optional positive integer (defaults to incrementing `github.run_number`).
- `publish_release`: `true` to create a GitHub Release with `Daily-Utility-v<version>.apk` and `.aab`.
- `deploy_target`: `internal` (default), `none`, or `production` (requires `confirm_production: DEPLOY_PRODUCTION` + `production` environment approval).

## Version Management

- `versionName`: Taken from `inputs.version_name`, then tag name without `v`, else `1.0.<github.run_number>`. Must match semantic versioning (`MAJOR.MINOR.PATCH`).
- `versionCode`: Taken from `inputs.version_code`, else `github.run_number`. Strictly positive integer (`1`–`2100000000`). Because `github.run_number` increments on every run, CI avoids duplicate version codes automatically.

## Downloading Artifacts

- **From any CI run**: Actions → **Android Release & Update Pipeline** → select run → **Artifacts** → `Daily-Utility-android-v<version>`.
- **From a tagged release**: Repository → **Releases** → `Daily Utility v<version>` → download `Daily-Utility-v<version>.apk` or `Daily-Utility-v<version>.aab`.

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
