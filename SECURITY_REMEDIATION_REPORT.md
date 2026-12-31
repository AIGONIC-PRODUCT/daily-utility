# Security Remediation Report — Daily Utility

## 1. Python Backend Dependencies (`pip-audit`)

| Package | Old Version | New Version | CVE(s) | Status |
| --- | --- | --- | --- | --- |
| `opentelemetry-api` | `1.44.0` (pulled by Logfire `4.9.0`) | **`1.46.2`** (`>=1.45.2,<2.0`) | `CVE-2026-114603`, `CVE-2026-126360` | **FIXED** (zero findings in `pip-audit`) |
| `logfire[fastapi,httpx,sqlalchemy]` | `4.9.0` (`>=3.0,<5.0`) | **`6.3.0`** (`>=6.2.0,<7.0`) | Transitive OTel cap + FastAPI compat | **FIXED** |
| `pillow` | `13.0.0` (transitive via `reportlab`) | `13.0.0` (latest on PyPI) | `CVE-2026-137940` (moderate, CVSS ~5.7, `ImageMath` `DIV_I`/`MOD_I`) | **UPSTREAM BLOCKED** — `13.1.0` not yet published on PyPI or GitHub tags |

### `CVE-2026-137940` Risk Assessment
- **Verified upstream status**: Checked PyPI JSON (`https://pypi.org/pypi/pillow/json`, latest: `13.0.0`) and GitHub tags (`python-pillow/Pillow`, latest tag: `13.0.0`).
- **Transitive source**: All `reportlab` releases (`4.5.1`, `5.0.0`, `5.2.0`) depend on `pillow` (`>=9.0.0` / `>=13.0.0`).
- **Actual reachability in Daily Utility**: The backend **never imports `PIL`, `pillow`, or `ImageMath`**, and never performs signed 32-bit `ImageMath` division/modulo on untrusted TIFF files.
- **CI policy**: Per instruction (*"Do not suppress security findings"*), `CVE-2026-137940` is **NOT** suppressed with `--ignore-vuln` in `quality.yml`. Re-run `pip-audit` and upgrade to `pillow>=13.1.0` immediately once upstream publishes `13.1.0`.

### Local Venv Note
- `pip-audit --strict` in the Python 3.11 scratch venv also listed `setuptools 65.5.0` (pre-installed by Python 3.11 `venv`; not a dependency in `backend/requirements.txt`). `pip-audit -r backend/requirements.txt` on the Python 3.12 CI runner checks only project dependencies.

## 2. Frontend Dependencies (`npm audit --omit=dev --audit-level=high`)
- **Result**: **0 high, 0 critical** (1 low, 3 moderate — `tar`, `glob`, `minimatch`, `@isaacs/nonrecursive-glob-match`). Exit code `0`.

## 3. Android Signing Key Exposure Audit
- **`HEAD` status**: `keystore.txt` and `release-keystore.jks` are **no longer tracked in `HEAD`** (removed in commit `eb987b4`).
- **Git history status**: Both files **still exist in historical commits** (`226f413`..`eb987b4^`).
- **`.gitignore` protection**: Excludes `*.jks`, `*.keystore`, `keystore.txt`, `android/keystore.properties`, `.env`, `**/.env`.
- **CI signing hygiene**: GitHub Actions reads signing credentials exclusively from repository secrets (`ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`), passes passwords via `-storepass:env` (never on CLI), validates exact 3-way SHA-256 certificate match (`6686918be969f812eb0a1374b2dadf85398f70cfc5098804d249598b23b17bc8`), and cleans up temporary keystores/logs in `if: always()`.
- **Recommended action**: Treat the previously committed keystore/credentials as exposed if the repository is shared or public. **Do NOT rewrite Git history silently or generate a replacement keystore blindly**; request an **upload-key reset** in Google Play Console (if Play App Signing is enabled) when ready to rotate, then purge historical blobs with `git filter-repo` in a coordinated maintenance window.
