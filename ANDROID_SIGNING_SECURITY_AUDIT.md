# Android Signing Security Audit — Daily Utility

- **Repository**: `https://github.com/AIGONIC-PRODUCT/daily-utility`
- **Audited commit**: `1debc223e0d9692f6bf88ac42fbd1f05e70e34b1`
- **Audit date**: `2026-12-31`
- **Policy**: Read-only audit — no keys were generated, rotated, printed, or deleted.

---

## 1. Current Signing Identity (Verified Live)

| Source | SHA-256 Certificate Fingerprint | Verified In |
| --- | --- | --- |
| Release Keystore (`ANDROID_KEYSTORE_BASE64`) | `6686918be969f812eb0a1374b2dadf85398f70cfc5098804d249598b23b17bc8` | Run #52 (`v1.0.3`), Run #56 (`main`) |
| Signed APK (`Daily-Utility-v*.apk`) | `6686918be969f812eb0a1374b2dadf85398f70cfc5098804d249598b23b17bc8` | `apksigner verify --verbose --print-certs` |
| Signed AAB (`Daily-Utility-v*.aab`) | `6686918be969f812eb0a1374b2dadf85398f70cfc5098804d249598b23b17bc8` | `keytool -printcert -jarfile` |

- **Debug signing rejected**: Workflow aborts if `CN=Android Debug` appears in keystore, APK, or AAB.
- **No unsigned fallback**: Workflow aborts if `app-release.apk` or `app-release.aab` is missing.
- **Password handling**: Passed via `-storepass:env ANDROID_KEYSTORE_PASSWORD` (never on CLI arguments or printed in logs).
- **Temp cleanup**: `android/keystore` and `/tmp/*.log` removed in `if: always()`.
- **`jarsigner` status**: Exits `4` (informational warning only: self-signed upload certificate + AGP `BUNDLE-METADATA/*` entries signed in `JarFile` but not in sequential `JarInputStream`). Zero fatal signature errors.

---

## 2. Historical Keystore Exposure Finding (**CRITICAL**)

| File | Introduced | Removed from `HEAD` | Current Status |
| --- | --- | --- | --- |
| `keystore.txt` | `226f413` (`2026-12-21`) | `eb987b4` (`2026-12-30`) | **Absent from `HEAD`, present in Git history** |
| `release-keystore.jks` | `226f413` (`2026-12-21`) | `eb987b4` (`2026-12-30`) | **Absent from `HEAD`, present in Git history** |

- **Current `.gitignore` protection**: Excludes `*.jks`, `*.keystore`, `keystore.txt`, `android/keystore.properties`, `.env`, `**/.env`.
- **Current `HEAD` check**: Zero keystore or credential files tracked on `main` (`1debc22`).
- **Risk**: Any collaborator, CI fork, or backup created before/containing commit `226f413` can recover the historical keystore and its metadata. If this repository is or ever was public, treat the current upload key (`668691...bc8`) as **compromised**.

---

## 3. Safe Remediation Plan (Do NOT Execute Without Coordinated Approval)

> **Never** delete or replace the upload key before checking Play App Signing status in Google Play Console. Losing the app signing key (if Play App Signing is *not* enabled) permanently prevents updating `aigonicai.com`.

1. **Check Play App Signing status** in Google Play Console → *App integrity → Play App Signing*:
   - **If Play App Signing IS enabled** *(recommended / standard for all new Play apps)*:
     1. Confirm an offline encrypted backup of the current keystore exists.
     2. Generate a **new upload keystore** offline (strong unique passwords, stored in a password manager + encrypted offline backup).
     3. Export its PEM public certificate: `keytool -export -rfc -keystore new-upload.jks -alias <alias> -file upload_certificate.pem`.
     4. In Play Console → *App integrity → Request upload key reset*, submit `upload_certificate.pem`.
     5. Wait for Google Play approval (typically 48 hours).
     6. Update the 4 GitHub repository secrets (`ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`) simultaneously.
     7. Test a tagged release build and verify the new 3-way SHA-256 fingerprint matches the new upload certificate.
   - **If the app has NOT been published to Play Console yet**:
     - You can safely adopt a brand-new upload key immediately *before* uploading the first bundle, then enroll in Play App Signing during first release.
2. **Purge Git history (coordinated maintenance window)**:
   - After rotating the key, run `git filter-repo --path keystore.txt --path release-keystore.jks --invert-paths` on a fresh mirror clone, coordinate force-push with all collaborators, and contact GitHub Support to clear cached objects if the repo was ever public.
3. **Update App Links (`assetlinks.json`)**:
   - Ensure `https://dailyutility.app/.well-known/assetlinks.json` and `https://dailyutility.in/.well-known/assetlinks.json` list the **Play App Signing** certificate SHA-256 fingerprint (not only the upload key).

## 4. `android/app/build.gradle` & `keystore.properties` Check
- `android/app/build.gradle` reads credentials exclusively from `ANDROID_KEYSTORE_PATH` / `ANDROID_KEYSTORE_PASSWORD` / `ANDROID_KEY_ALIAS` / `ANDROID_KEY_PASSWORD` env vars (or untracked local `keystore.properties`). Zero hardcoded passwords exist in Gradle files.
- `android/keystore.properties.example` contains placeholders only.
