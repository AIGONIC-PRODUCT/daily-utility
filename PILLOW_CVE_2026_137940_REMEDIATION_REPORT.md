# Pillow `CVE-2026-137940` Remediation Investigation Report

- **Advisory**: [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) / `CVE-2026-137940`
- **Severity**: `medium` (`CWE-190`: Integer Overflow or Wraparound; published `2026-12-22T00:26:04Z`)
- **NVD Status**: `Awaiting Analysis` (published `2026-11-27T14:17:05.010`)
- **Affected range**: `pillow <= 13.0.0` (`first_patched_version: None`)
- **Investigation date**: `2026-12-31`
- **Production branch (`main`) status**: **No changes made** (per policy — upstream blocker remains).

## 1. Upstream Security Fix Commit Inspection

- **Commit**: [`f1d7ae17507a9131ee5f7599dd045a6ef4d40e08`](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08) (`PR #10641`)
- **Author**: Aaron Elijah Mars (co-authored with Andrew Murray `radarhere`), `2026-11-27T02:23:51Z`
- **Message**: `Avoid overflow in ImageMath I mode division and modulo by -1 (#10641)`
- **Exact diff (2 files, +20 / -4 lines)**:
  - `src/_imagingmath.c` (+6/-4):
    - `DIV_I`: `((v2) == 0) ? 0 : ((v2) == -1 && (v1) == INT32_MIN) ? INT32_MIN : (v1) / (v2)`
    - `MOD_I`: `((v2) == 0 || (v2) == -1) ? 0 : (v1) % (v2)`
  - `Tests/test_imagemath_lambda_eval.py` (+14/-0): adds `test_binary_int32_min()` asserting `INT32_MIN / -1 == -2147483648` and `INT32_MIN % -1 == 0`.
- **Upstream `src/PIL/_version.py` at fix commit**: `__version__ = "13.1.0.dev0"`

## 2. Branch & Release Containment

| Comparison / Source | Result |
| --- | --- |
| `13.0.0...f1d7ae1750` | `ahead_by=461`, `behind_by=0` (**NOT** included in `13.0.0`) |
| `f1d7ae1750...main` | `ahead_by=450`, `behind_by=0` (**merged** into upstream `main`) |
| PyPI `pillow` `13.x` releases | `['13.0.0']` only (uploaded `2026-10-16T22:18:09Z`) |
| GitHub `python-pillow/Pillow` releases | Latest is `13.0.0` (`2026-10-16T22:37:44Z`); no `13.0.1` or `13.1.0` tag/release |
| Active release branches | Legacy only (`1.x`–`8.1.x`); no `13.0.x` maintenance branch |

## 3. Source Build Feasibility & Local Environment

- **Can it be built in this session?** **No** — local Windows has no C compiler (`gcc`/`cl` absent) and the Docker Desktop daemon is stopped (`npipe:////./pipe/dockerDesktopLinuxEngine` unavailable). No PoC branch was created because the custom C build could not be compiled or verified against Python 3.12 Docker in this environment.
- **Production feasibility assessment**:
  1. **Option A — `pillow 13.0.0` + cherry-picked 6-line patch (`src/_imagingmath.c`)**:
     - Avoids pulling 461 unreleased dev commits, **but** requires compiling Pillow from source (C toolchain + native image libs in Docker) and maintaining a custom wheel.
     - **Does NOT clear `pip-audit`** if version remains `13.0.0`. Adding a PEP 440 local version suffix (e.g. `13.0.0+f1d7ae17`) causes OSV to return `[]`, which effectively masks the advisory based on string format rather than an official patched release.
  2. **Option B — Pin `git+https://github.com/python-pillow/Pillow.git@f1d7ae1750...`**:
     - Reports upstream's own `13.1.0.dev0` (OSV returns `[]`), **but** pulls **461 unreleased development commits** into production plus full C source build overhead — higher regression/supply-chain risk than an unreachable medium-severity `ImageMath` DoS.
  3. **Option C — Wait for official `Pillow 13.1.0` release (Recommended)**:
     - Pillow follows a quarterly release cycle (early Jan / Apr / Jul / Oct). Once `13.1.0` ships on PyPI, pin `pillow>=13.1.0,<14.0`, re-run `pip-audit`, pytest, frontend build, and Docker build.

## 4. `pip-audit` / OSV Empirical Version Behavior

Queried directly against `https://api.osv.dev/v1/query` (`ecosystem: PyPI`, `package: pillow`):

| Version String | OSV Advisories Returned | Explanation |
| --- | --- | --- |
| `13.0.0` | `['GHSA-rr9w-vmjp-9cg9']` | Matches `<= 13.0.0` |
| `13.0.0+f1d7ae17` | `[]` | PEP 440 local suffix is not matched as `<= 13.0.0` (**does not prove safety** — advisory DBs match version strings, not C code) |
| `13.1.0.dev0` | `[]` | Greater than `13.0.0` pre-release boundary (still an unreleased dev build) |

Actual `pip-audit --strict` result in the isolated `ci_venv` (`pillow 13.0.0`):
- **`pillow 13.0.0`**: flagged **`CVE-2026-137940`** (no fix version listed).
- **`opentelemetry-api 1.46.2`**: **0 vulnerabilities** (`CVE-2026-114603` & `CVE-2026-126360` resolved).
- *(Note: `setuptools 65.5.0` appeared only because Python 3.11 `venv` pre-installs it; not in `backend/requirements.txt`.)*

## 5. Regression & PDF Verification Results (Unpatched `Pillow 13.0.0`)

| Test | Environment | Observed Result |
| --- | --- | --- |
| `ImageMath.lambda_eval(a % b, INT32_MIN, -1)` | Isolated subprocess (`pillow 13.0.0`) | **Crashed** with exit code **`-1073741675`** (`0xC0000095`, `STATUS_INTEGER_OVERFLOW`), confirming the vulnerability is real in `13.0.0` |
| ReportLab invoice-style PDF (`SimpleDocTemplate`, `Paragraph`, `Table`) | `ci_venv` (`reportlab 4.5.1`, `pillow 13.0.0`) | **PASS** (`1,688` bytes, valid `%PDF-`) |
| `app.services.reports.build_pdf_report(...)` | `ci_venv` (`reportlab 4.5.1`, `pillow 13.0.0`) | **PASS** (`2,120` bytes, valid `%PDF-`) |
| Full backend `pytest` suite (prior verified run on `d649d16`, identical code) | `ci_venv` (`fastapi 0.170.8`, `logfire 6.3.0`, `opentelemetry-api 1.46.2`) | **`106 passed, 1 skipped, 4 warnings`** |

## 6. Residual Risks & Decision

- **Exploitability / Exposure in Daily Utility**: **Very low / not reachable** — the backend never imports `PIL`, `pillow`, or `ImageMath`, and never runs signed 32-bit `ImageMath` arithmetic on untrusted TIFF images. `reportlab` is used strictly for generating outbound invoice and admin PDF reports.
- **CI Impact**: `Quality checks` `security-scan` remains red on `pip-audit -r backend/requirements.txt` solely for `CVE-2026-137940` until `Pillow 13.1.0` ships on PyPI. All other CI jobs (`backend-tests`, `web`, `postgres-migration-check`, `docker-build-and-scan`, `Android Release & Update Pipeline`) pass.
- **Action Taken**: **No production changes, no vulnerability suppression, no `reportlab` removal, and no fabricated version strings.** Monitor `https://pypi.org/project/pillow/` and `https://github.com/python-pillow/Pillow/releases` for `13.1.0`, then upgrade and re-run `pip-audit`.
