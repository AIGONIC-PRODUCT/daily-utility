# Android & Google Play Store Readiness Report — Daily Utility

## 1. Current Build & Configuration Audit

| Setting | Configured Value | Status |
| --- | --- | --- |
| Framework | Capacitor `9.2.0` (`capacitor.config.ts`) | OK |
| `applicationId` / Package | `aigonicai.com` (consistent in `capacitor.config.ts` & `android/app/build.gradle`) | OK |
| `minSdkVersion` | `26` (Android 8.0+) | OK |
| `compileSdkVersion` | `37` | OK |
| `targetSdkVersion` | `37` (exceeds Google Play Aug 31, 2026 API 36 requirement!) | **PASS** |
| `versionName` / `versionCode` | Semver validated; auto-incremented via `github.run_number` | OK |
| Release minification | `minifyEnabled true`, `shrinkResources true` | OK |
| Signed AAB generation | Verified live on GitHub Actions (`Daily-Utility-v1.0.3.aab`, `2,784,357` bytes) | **PASS** |
| 3-way cert verification | Keystore == APK == AAB SHA-256 (`6686918be969f812eb0a1374b2dadf85398f70cfc5098804d249598b23b17bc8`) | **PASS** |
| Non-debug signing | Enforced (`CN=Android Debug` rejected) | **PASS** |
| Background location | `ACCESS_BACKGROUND_LOCATION` **not** requested (foreground only) | **PASS** |
| `app_name` (`strings.xml`) | `daily-utility` (lowercase) | **Recommend**: `Daily Utility` |

## 2. Declared Permissions (`android/app/src/main/AndroidManifest.xml`)
- `INTERNET`
- `ACCESS_COARSE_LOCATION` / `ACCESS_FINE_LOCATION` (foreground location only)
- `POST_NOTIFICATIONS`
- `CAMERA` (verification docs / media upload)
- `RECORD_AUDIO` (voice search / voice assistant)

## 3. Remaining Google Play Store Launch Blockers (Manual / Product Items)

> A successful signed AAB build does **not** equal Play Store approval. Complete these items before submitting to Production:

1. **Privacy Policy URL (Mandatory)**: No hosted Privacy Policy page or URL exists in the codebase yet. Publish a public HTTPS Privacy Policy covering location, camera, microphone, notifications, payments, and OTP data, and link it in Play Console + in-app Settings.
2. **Account Deletion Flow (Mandatory)**: Google Play requires both an in-app and web-accessible account/data deletion request flow for apps that support account creation. None was found in `frontend/src/`.
3. **Data Safety Form**: Complete Google Play Console's Data Safety declaration matching location, phone number, name, email, photos/documents, audio, and payment transactions.
4. **Network Security Config & Backup Hardening**:
   - Add `android/app/src/main/res/xml/network_security_config.xml` explicitly setting `cleartextTrafficPermitted="false"` for release builds.
   - Review `android:allowBackup="true"` in `AndroidManifest.xml` (recommended: `false` or restrict via `dataExtractionRules` so auth tokens/cache are excluded).
5. **Play Console Service Account**: Add repository secret `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` (see [docs/GOOGLE_PLAY_DEPLOYMENT_GUIDE.md](docs/GOOGLE_PLAY_DEPLOYMENT_GUIDE.md)) and create the initial release in Play Console with package `aigonicai.com`.
6. **Production Approval Gate**: Create GitHub Environment **`production`** with Required Reviewers before using `deploy_target: production`.
7. **Keystore Rotation Plan**: Because `keystore.txt` and `release-keystore.jks` appeared in historical Git commits (removed from `HEAD` in `eb987b4`), schedule a Play Console upload-key reset if the repo is shared or public.
8. **Store Listing Assets**: App icon (512×512), feature graphic (1024×500), phone/tablet screenshots, content rating questionnaire, and polish `app_name` from `daily-utility` to `Daily Utility`.
