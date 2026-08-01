# Changelog

All notable changes to this project will be documented in this file.

## 0.1.1 - 2026-08-02

- Serialize transport connection, transaction, and shutdown lifecycle operations
  to prevent concurrent users from racing transport teardown and reopening.
- Add regression coverage for concurrent transport lifecycle operations.

## 0.1.0 - 2026-07-30

- Initial public release.
- Add serial RTU and transparent TCP RTU transports.
- Add safe wake, retry, stream recovery, scanning, and hardware probe support.
- Decode ESM-48100B1/V112 dynamic data, alarms, settings, and electronic labels.
- Keep live communication read-only by default and restrict optional writes to
  verified, allowlisted controls.
