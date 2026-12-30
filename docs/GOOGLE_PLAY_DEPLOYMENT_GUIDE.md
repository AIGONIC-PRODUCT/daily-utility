# Google Play Deployment Guide — Daily Utility

## Package Details
- **Application ID / Package Name**: `aigonicai.com`
- **Artifact Uploaded**: `Daily-Utility-v<version>.aab` (signed Android App Bundle)
- **Action**: `r0adkll/upload-google-play@v1`

## One-Time Google Play Console Setup

1. **Create the app** in Google Play Console (if not already created) with package name **`aigonicai.com`**.
2. **Enable Play App Signing** and upload the first signed `.aab` manually if required by Google Play (Google Play API cannot upload to an app that has never had an initial bundle uploaded manually).
3. **Create a Service Account**:
   - Open Google Cloud Console → IAM & Admin → Service Accounts.
   - Create a service account (e.g. `daily-utility-play-ci`).
   - Enable the **Google Play Android Developer API**.
   - Generate a JSON key and download it securely.
4. **Grant Play Console Permissions**:
   - Play Console → **Users and permissions → Invite new users**.
   - Enter the service account email.
   - Grant access to **Daily Utility (`aigonicai.com`)** with:
     - *View app information and download bulk reports*
     - *Release to testing tracks* (Internal Testing)
     - *Release apps to production* (only if using CI production releases)
5. **Save the JSON Key in GitHub Secrets**:
   - Add the raw JSON content as repository secret **`GOOGLE_PLAY_SERVICE_ACCOUNT_JSON`**.
   - Delete the local copy of the JSON key once stored.

## Deployment Tracks

### Internal Testing (Default)
- Triggered automatically on **`v*` tag pushes** or manual dispatch with `deploy_target: internal` (default).
- Uploads `Daily-Utility-release.aab` to the **`internal`** track.
- Skips gracefully with a notice if `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` is not yet configured.

### Production (Explicit Manual Approval Required)
- Never runs automatically on pushes or tags.
- Trigger manually via **Actions → Android Release & Update Pipeline → Run workflow**:
  - `deploy_target`: `production`
  - `confirm_production`: `DEPLOY_PRODUCTION`
- Protected by the **`production`** GitHub Environment (configure Required Reviewers in Repository Settings).
- Fails loudly if `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` is missing or confirmation does not match `DEPLOY_PRODUCTION`.

## Version Code Requirements
Google Play rejects duplicate or decreasing `versionCode` values. By default, CI sets `versionCode = github.run_number`, which strictly increases on every run.
