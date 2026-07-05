# PRCard iOS Physical-Device Readiness Proof - 2026-07-05

This record captures the first Apple Agent Kit iOS physical-device readiness proof against an approved private preview iPhone. It is intentionally narrower than physical smoke: it proves the device can be resolved and is ready without installing, launching, starting WDA/Appium, running UI tests, taking screenshots, or publishing raw device inventory.

## What Was Proved

- A private iOS app repo can bind the new `ios-physical-device/v1` contract through a private adapter.
- The physical-device adapter can pin the Apple Agent Kit commit used by a self-hosted runner.
- A readiness command can emit a sanitized receipt that validates against the public AAK receipt validator.
- Receipt validation can verify adapter target binding, dispatch mode, approval reference, readiness booleans, privacy assertions, and artifact hashes.

## Public Pieces

- Public kit repository: `neonwatty/apple-agent-kit`
- App repository: `prcard/prcard-ios`
- Apple Agent Kit commit used by the private adapter: `287bf9e2bc1b8e7cdb7b8dd26ec4bf489b2e3434`
- Receipt schema: `ios-physical-device/v1`
- Receipt kind: `ios-physical-device.receipt`
- Command mode: `readiness`

## Private Pieces

- The real device name, CoreDevice identifier, Xcode device identifier, runner labels, signing setup, local paths, and raw preflight output stayed private.
- The app bundle identifier stayed in the private adapter and private receipt validation context.
- Generated receipt and log artifacts were not committed.
- The approval reference was an opaque sanitized identifier.

## Local Proof Run

- Trigger: local private readiness command
- Result: succeeded
- Mode: readiness
- Sanitized device alias: `preview-iphone`
- Observed event count: 5
- Verified artifact count: 1
- Withheld artifact count: 3
- Sanitized log size: 319 bytes
- Sanitized log SHA-256: `99a8e88c2a4a47a8cb0d603989433a163a9a4133e4e176802b46fa34db3bcef9`

The validated receipt reported:

- `xcodeAvailable`: true
- `devicectlAvailable`: true
- `deviceResolved`: true
- `deviceLocked`: false
- `automationModeReady`: true
- `installAttempted`: false
- `launchAttempted`: false
- `wdaAttempted`: false
- `screenshots`: `none`
- `rawAccessibilityTrees`: false

## Validation Commands

From the private app repo:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py prepare-ios-physical-device \
  --adapter .apple-agent-kit.json \
  --script /tmp/prcard-aak-ios-physical-readiness.sh \
  --approval ios-physical-device \
  --approval-ref preview-readiness-20260705 \
  --mode readiness \
  --json

bash /tmp/prcard-aak-ios-physical-readiness.sh

python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/aak-ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode readiness \
  --approval-ref preview-readiness-20260705 \
  --verify-artifacts \
  --json
```

The validator returned `"ok": true`, `"result": "succeeded"`, and one verified sanitized log artifact.

## Explicit Non-Goals

This proof did not run:

- app build
- app install
- app launch
- product test
- UI test
- WDA/Appium
- screenshots or screen recording
- raw accessibility tree collection
- raw device inventory publication
- live account or production data flows

The strongest realistic failure mode was that a physical-device readiness lane might accidentally publish private device identifiers or promote itself into app install, launch, WDA, or screenshot behavior. The proof addressed that with the AAK receipt schema, adapter-bound receipt validation, explicit readiness mode, sanitized approval reference, verified artifact hash, and withheld raw evidence.

## Follow-Up

Run the same readiness path through the rendered private GitHub Actions workflow on the approved physical runner. After a default-branch readiness proof is repeatable, consider a separate physical smoke contract that explicitly records install, launch, XCTest, and screenshot policy decisions.
