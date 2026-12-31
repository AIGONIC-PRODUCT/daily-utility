# Google Play Store Release Checklist — Daily Utility (`aigonicai.com`)

Track every item before promoting to **Internal Testing** or **Production**. Items marked **Blocker** must be completed and verified first.

## A. Security & Signing (CRITICAL / HIGH)
- [ ] **[CRITICAL] Confirm Play App Signing status** in Google Play Console for `aigonicai.com`.
- [ ] **[CRITICAL] Rotate exposed upload key** (`keystore.txt` & `release-keystore.jks` were in commits `226f413`..`eb987b4^`) via Play Console upload-key reset (or generate fresh before first Play upload if unpublished). Update the 4 GitHub signing secrets only after rotation.
- [ ] **[CRITICAL] Purge historical keystore blobs** (`git filter-repo`) during a coordinated maintenance window after key rotation.
- [ ] **[HIGH] Add `network_security_config.xml`** with `cleartextTrafficPermitted="false"` for release builds and reference it in `AndroidManifest.xml`.
- [ ] **[HIGH] Harden backup settings** (`android:allowBackup="false"` or explicit `dataExtractionRules` / `fullBackupContent` excluding auth tokens and cached PII).
- [ ] **[MEDIUM] Monitor & upgrade Pillow** once `Pillow 13.1.0` ships on PyPI (`CVE-2026-137940`, currently unsuppressed in `pip-audit`).

## B. Policy & Compliance (CRITICAL)
- [ ] **[CRITICAL] Publish public HTTPS Privacy Policy URL** covering location, camera, microphone, notifications, OTP/phone, payments, and chatbot data; link in Play Console and in-app Settings.
- [ ] **[CRITICAL] Implement Account & Data Deletion flow** (both in-app button + backend endpoint AND web-accessible deletion request URL for Play Console).
- [ ] **Complete Data Safety form** matching foreground location, personal info, photos/documents, audio, payments, and messages.
- [ ] **Add brief runtime disclosure copy** before requesting foreground GPS, camera, and microphone permissions (if not already shown in context).
- [ ] **Complete Content Rating & Target Audience questionnaires** in Play Console.

## C. Play Console & GitHub Actions Setup (HIGH / MEDIUM)
- [ ] **[HIGH] Create app `aigonicai.com`** in Play Console and upload the initial signed `.aab` manually once (required by Google Play API).
- [ ] **[HIGH] Create Google Cloud service account**, enable Google Play Android Developer API, invite it to Play Console with release permissions on `aigonicai.com`, and store raw JSON as repository secret `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON`.
- [ ] **[MEDIUM] Enable GitHub branch protection on `main`** (require PR reviews + status checks).
- [ ] **[MEDIUM] Configure GitHub Environment `production`** with **Required reviewers** to enforce manual approval on `deploy-play-production`.
- [ ] **[LOW] Update workflow notice path** in `.github/workflows/android-release.yml` line 528 from `GOOGLE_PLAY_DEPLOYMENT_GUIDE.md` to `docs/GOOGLE_PLAY_DEPLOYMENT_GUIDE.md`.

## D. Store Listing & Polish (LOW)
- [ ] **[LOW] Rename `app_name` & `title_activity_main`** in `android/app/src/main/res/values/strings.xml` from `daily-utility` to `Daily Utility`.
- [ ] **[LOW] Verify `assetlinks.json`** on `https://dailyutility.app/.well-known/assetlinks.json` and `https://dailyutility.in/.well-known/assetlinks.json` with the **Play App Signing** SHA-256 fingerprint.
- [ ] Prepare Play Store graphics: 512×512 app icon, 1024×500 feature graphic, phone & tablet screenshots, short/full descriptions, and support contact email.

## E. Controlled Release Procedure (After Blockers Are Cleared)
- [ ] Ensure `versionName` (semver) is unused and `versionCode` > last Play Console upload.
- [ ] Tag and push release: `git tag -a v1.1.0 -m "Daily Utility v1.1.0" && git push origin v1.1.0`
- [ ] Verify `build-android-release` passes (3-way SHA-256 match, non-debug, `aapt2` metadata check).
- [ ] Verify `publish-github-release` creates GitHub Release with `Daily-Utility-v1.1.0.apk` and `.aab`.
- [ ] Verify `deploy-play-internal` uploads to **Internal Testing** and smoke-test on physical Android devices (login/OTP, location, booking, chat, Razorpay test mode, PDFs, deep links).
- [ ] Only after Internal Testing sign-off: manually dispatch `deploy_target: production` with `confirm_production: DEPLOY_PRODUCTION` and approve the **`production`** GitHub Environment gate.
