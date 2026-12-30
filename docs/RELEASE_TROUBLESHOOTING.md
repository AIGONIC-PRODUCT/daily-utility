# Android Release Troubleshooting — Daily Utility

## 1. `Missing VITE_API_URL` / `Invalid VITE_API_URL`
- **Cause**: `VITE_API_URL` is unset, scoped only to a GitHub Environment, uses `http://`, does not end with `/api`, or points to `localhost` / private IP / placeholder domain.
- **Fix**: Set `VITE_API_URL` under **Settings → Secrets and variables → Actions → Variables** as `https://<your-production-backend-domain>/api`, or pass `api_url` during manual `workflow_dispatch`.

## 2. `Missing required Android signing secrets`
- **Cause**: One or more of `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` is missing at repository scope.
- **Fix**: Add all 4 secrets under **Settings → Secrets and variables → Actions → Secrets**. Confirm the base64 string decodes cleanly (`Decoded Android keystore file is empty` indicates invalid base64).

## 3. `Release APK is signed with a debug certificate!`
- **Cause**: Gradle fell back to debug signing or the wrong keystore was uploaded to `ANDROID_KEYSTORE_BASE64`.
- **Fix**: Verify the uploaded keystore contains your release key alias (never a debug keystore).

## 4. `APK package ID / versionCode / versionName mismatch`
- **Cause**: `capacitor.config.ts` or `android/app/build.gradle` diverged from `aigonicai.com`, or Gradle ignored `-PVERSION_CODE` / `-PVERSION_NAME`.
- **Fix**: Confirm both files specify `aigonicai.com` and read `project.findProperty("VERSION_CODE")` / `project.findProperty("VERSION_NAME")`.

## 5. `jarsigner: jar verified` failure on AAB
- **Cause**: Signing credentials mismatch (`keyAlias` or `keyPassword` incorrect) or Gradle failed to sign the release bundle.
- **Fix**: Double-check `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`, and `ANDROID_KEYSTORE_PASSWORD`.

## 6. Gradle / Java / Android SDK Failures
- **Java version**: CI uses Temurin **21** matching Gradle `9.8.2` and AGP `9.4.1`.
- **SDK licenses**: Handled automatically via `yes | "$SDKMANAGER" --licenses`.
- **Memory**: `android/gradle.properties` sets `org.gradle.jvmargs=-Xmx1536m`.

## 7. Google Play Upload Errors
- **`Version code N has already been used`**: Increment `version_code` input or wait for a higher `github.run_number`.
- **`Package not found`**: Manually create app `aigonicai.com` in Play Console and upload the initial release bundle once.
- **`The caller does not have permission`**: Verify the service account email is invited in Play Console → **Users and permissions** with release permissions on `aigonicai.com`.
- **`GOOGLE_PLAY_SERVICE_ACCOUNT_JSON is not configured`**: Internal Testing cleanly skips until the secret is added; Production blocks with an error.

## 8. GitHub Release Permission Errors
- **Cause**: Repository workflow permissions set to read-only.
- **Fix**: Confirm **Settings → Actions → General → Workflow permissions** allows `publish-github-release`'s explicit `permissions: contents: write`.
