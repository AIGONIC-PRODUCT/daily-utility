# Google Play Store Readiness Audit — Daily Utility

- **Repository**: `https://github.com/AIGONIC-PRODUCT/daily-utility`
- **Audited commit**: `1debc223e0d9692f6bf88ac42fbd1f05e70e34b1` (`main`)
- **Audit date**: `2026-12-31`
- **Overall verdict**: **NOT READY FOR GOOGLE PLAY PRODUCTION** (`3 CRITICAL`, `3 HIGH`, `3 MEDIUM`, `3 LOW` findings open).

---

## 1. Verified Build & Release Metadata

| Field | Value | Evidence | Status |
| --- | --- | --- | --- |
| Framework | Capacitor `9.2.0` (React 18 + Vite web bundle) | `capacitor.config.ts` | PASS |
| `applicationId` / Package | `aigonicai.com` | `capacitor.config.ts`, `android/app/build.gradle` | PASS |
| Latest CI build (`main`) | `versionName=1.0.56`, `versionCode=56` | Run #56 (`52903092187`), artifact `Daily-Utility-android-v1.0.56` (`4,733,933` bytes) | PASS |
| Latest tagged GitHub Release | `v1.0.3` (`Daily-Utility-v1.0.3.apk` `2,204,526` B, `.aab` `2,784,357` B) | `/releases/latest` | PASS |
| `minSdkVersion` | `26` (Android 8.0+) | `android/variables.gradle` | PASS |
| `compileSdkVersion` / `targetSdkVersion` | `37` / `37` (exceeds Aug 31, 2026 API 36 requirement) | `android/variables.gradle` | PASS |
| Edge-to-edge support | `EdgeToEdge.enable(this)` | `MainActivity.java` | PASS |
| Minification / shrinking | `minifyEnabled true`, `shrinkResources true` | `android/app/build.gradle` | PASS |
| Signing verification | 3-way SHA-256 match (keystore == APK == AAB), non-debug | Run #56 & Run #52 (`6686918be969f812eb0a1374b2dadf85398f70cfc5098804d249598b23b17bc8`) | PASS |
| Background location | `ACCESS_BACKGROUND_LOCATION` **not** declared | `AndroidManifest.xml` | PASS |

---

## 2. Prioritized Findings

### CRITICAL
1. **C-1 — Historical Release Keystore & Credentials Exposed in Git History**
   - `keystore.txt` and `release-keystore.jks` were committed in `226f413` (`2026-12-21`) and removed from `HEAD` in `eb987b4` (`2026-12-30`), but remain readable in Git history.
   - See [ANDROID_SIGNING_SECURITY_AUDIT.md](ANDROID_SIGNING_SECURITY_AUDIT.md) for safe remediation without breaking Play App Signing.
2. **C-2 — Missing Privacy Policy URL & In-App Privacy Policy**
   - No Privacy Policy page, route, or public HTTPS URL exists in `frontend/src/`. Mandatory for Google Play review and Data Safety declarations.
3. **C-3 — Missing Account Deletion Flow (In-App & Web)**
   - Audited all `@router.delete` endpoints in `backend/app/endpoint/v1/` — **zero** account-deletion endpoints exist (only location, favorites, addresses, docs, bank accounts, leaves, portfolio). Google Play requires both an in-app and web-accessible account/data deletion mechanism for apps supporting account creation.

### HIGH
4. **H-1 — `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` Not Configured**
   - Verified in Run #52 (`v1.0.3`): `deploy-play-internal` skipped upload cleanly because the secret is unset. Play Store Console app creation, initial manual bundle upload (if new), and service account permissions remain pending.
5. **H-2 — Missing `network_security_config.xml` (Cleartext Traffic Policy)**
   - `AndroidManifest.xml` does not specify `android:networkSecurityConfig` explicitly forbidding cleartext HTTP (`cleartextTrafficPermitted="false"`) for release builds.
6. **H-3 — `android:allowBackup="true"` Enabled Without Backup Exclusions**
   - `AndroidManifest.xml` enables Android Auto Backup globally without `android:fullBackupContent` or `android:dataExtractionRules`, risking backup of cached tokens/session data.

### MEDIUM
7. **M-1 — Upstream-Blocked Backend CVE (`pillow 13.0.0` — `CVE-2026-137940`)**
   - Transitive via `reportlab`. PyPI latest is `13.0.0`; `GHSA-rr9w-vmjp-9cg9` has `first_patched_version: None`. `pip-audit` remains unsuppressed and red until `Pillow 13.1.0` ships. Backend never imports `PIL` or `ImageMath`.
8. **M-2 — `main` Branch Protection Disabled (`protected=False`)**
   - Verified via GitHub API: anyone with write access can push directly to `main` without PR reviews or required status checks.
9. **M-3 — GitHub Environment `production` Reviewer Gate Unverified**
   - `deploy-play-production` specifies `environment: production` and requires `confirm_production == 'DEPLOY_PRODUCTION'`, but repository environment reviewer rules require manual confirmation in GitHub Settings (not verifiable anonymously).

### LOW
10. **L-1 — Lowercase `app_name` (`daily-utility`)**
    - `android/app/src/main/res/values/strings.xml` sets `app_name` and `title_activity_main` to `daily-utility` instead of `Daily Utility`.
11. **L-2 — Stale Doc Path in Workflow Notice**
    - `.github/workflows/android-release.yml` line 528 references `GOOGLE_PLAY_DEPLOYMENT_GUIDE.md` instead of `docs/GOOGLE_PLAY_DEPLOYMENT_GUIDE.md` (moved in `eb987b4`).
12. **L-3 — Deep Link App Links Assetlinks Verification Unconfirmed**
    - `AndroidManifest.xml` declares `android:autoVerify="true"` for `https://dailyutility.app/track` and `https://dailyutility.in/track`. Both domains must host valid `/.well-known/assetlinks.json` containing the **Play App Signing** certificate SHA-256 fingerprint (not only the upload key).

---

## 3. Release Workflow Behavior Verification (No Publish Performed)

| Job | Exact `if:` Condition | Current Behavior on `main` Push |
| --- | --- | --- |
| `build-android-release` | Always | Builds, signs, verifies 3-way cert match, cleans up keystore, uploads artifact |
| `publish-github-release` | `startsWith(github.ref, 'refs/tags/v') \|\| (event_name == 'workflow_dispatch' && inputs.publish_release)` | **Skipped** (requires tag or explicit flag; duplicate-tag guard active) |
| `deploy-play-internal` | `startsWith(github.ref, 'refs/tags/v') \|\| (event_name == 'workflow_dispatch' && inputs.deploy_target == 'internal')` | **Skipped** (and skips gracefully when `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` unset) |
| `deploy-play-production` | `event_name == 'workflow_dispatch' && inputs.deploy_target == 'production'` | **Skipped** (manual dispatch + `DEPLOY_PRODUCTION` + `production` env only) |

## 4. Declared Permissions vs. Data Safety Alignment
Declared in `AndroidManifest.xml`: `INTERNET`, `ACCESS_COARSE_LOCATION`, `ACCESS_FINE_LOCATION` (foreground only), `POST_NOTIFICATIONS`, `CAMERA`, `RECORD_AUDIO`. Data Safety form must declare:
- **Location** (approximate & precise, foreground service search & worker tracking)
- **Personal info** (name, email, phone number)
- **Photos / Files** (worker verification documents & work photos)
- **Audio** (voice search / voice assistant — ephemeral, not stored unless specified)
- **Financial info** (payment records via Razorpay; no card numbers stored directly)
- **App activity / messages** (booking chat & chatbot history)
