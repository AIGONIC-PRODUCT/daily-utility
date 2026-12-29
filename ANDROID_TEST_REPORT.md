# Daily Utility – Android Test Report

**Audit Date:** 2026-12-29 | **Host Tooling:** `adb=False`, `java=False`, `gradle=False` (no Android SDK/emulator/device connected).

---

## 1. Test Matrix

| Test ID | Scenario | Expected | Actual | Status | Recommended Action |
|---|---|---|---|---|---|
| AND-01 | APK installation | Installs cleanly | No `adb`/device | **BLOCKED** | Build via GitHub Actions `android-release.yml` & install on physical device/emulator |
| AND-02 | Login & registration | OTP flow works | No device | **BLOCKED** | Test `+919999999991` / `+919999999992` against staging API |
| AND-03 | Navigation & nested routes | Smooth transitions | No device | **BLOCKED** | Run on Android 13–15 device |
| AND-04 | Hardware back button | Pops history instead of exiting app | Code verified (`App.tsx`), untested on device | **BLOCKED** | Verify single Capacitor `backButton` listener on device |
| AND-05 | Topbar visibility & Edge-to-Edge safe-area | Clears status bar/cutout | CSS verified (`env(safe-area-inset-top)`), untested on device | **BLOCKED** | Verify on notched Android 15 device |
| AND-06 | Location permissions & GPS | Explicit user prompt only | Code verified, untested on device | **BLOCKED** | Test Allow / Deny / GPS-off paths |
| AND-07 | Notifications | Delivered properly | No device / FCM | **BLOCKED** | Test foreground & background notifications |
| AND-08 | Network failure / offline banner | Graceful banner | No device | **BLOCKED** | Toggle airplane mode during booking fetch |
| AND-09 | App background / foreground | State preserved | No device | **BLOCKED** | Background for 60s and resume |
| AND-10 | Crash recovery | Restores session | No device | **BLOCKED** | Force-stop and relaunch |
