# iOS Physical-Device Smoke Proof - 2026-07-05

This record captures a sanitized proof that the Apple Agent Kit iOS physical-device lane can promote from readiness to install-and-launch smoke in a private iOS preview app repository. It intentionally records only public-safe receipt facts and sanitized evidence hashes.

## What Was Proved

- A private iOS app repo can pin a public Apple Agent Kit commit and consume the rendered `ios-physical-device` workflow.
- The workflow can validate the private adapter, prepare an explicitly approved smoke command, run physical-device preflight, install the approved preview app, launch it, validate the receipt, and upload only allowlisted sanitized artifacts.
- The smoke contract can prove install and launch without WDA/Appium, screenshots, raw accessibility trees, raw device inventory, raw logs, or private local paths.

## Public Pieces

- Public kit repository: `neonwatty/apple-agent-kit`
- Apple Agent Kit commit used by the private adapter: `7818bffbc4ba69212e3c92eb869ab158b5854b2a`
- Downstream repo class: private iOS preview app repository
- Receipt schema: `ios-physical-device/v1`
- Receipt kind: `ios-physical-device.receipt`
- Command mode: `smoke`
- Run date: `2026-07-05`

## Private Pieces

- The downstream repository name, private PRs, runner labels, device name, device identifiers, signing setup, bundle identifier, local paths, approval context, raw preflight output, raw install output, and raw launch output stayed private.
- Generated receipt and log artifacts were downloaded for validation but not committed.
- The approval reference was an opaque sanitized identifier.

## Smoke Proof Run

- Trigger: default-branch private workflow dispatch
- Result: succeeded
- Mode: smoke
- Observed event count: 7
- Sanitized artifact count: 1
- Sanitized log size: 404 bytes
- Sanitized log SHA-256: `09273241407e9f0452196279697d21c75ae3a92785081a459f2e8ffaac45e30e`
- Withheld evidence count: 5
- Withheld evidence classes:
  - raw preflight log
  - raw install and launch log
  - raw device inventory
  - screenshots
  - raw accessibility trees

The validated receipt reported:

- `xcodeAvailable`: true
- `devicectlAvailable`: true
- `deviceResolved`: true
- `deviceLocked`: false
- `automationModeReady`: true
- `physicalDeviceActions`: true
- `installAttempted`: true
- `launchAttempted`: true
- `wdaAttempted`: false
- `screenshots`: `none`
- `rawAccessibilityTrees`: false
- preflight command result: `succeeded`
- install-and-launch command result: `succeeded`

## Validation Commands

From the private app repo, using the public Apple Agent Kit checkout:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-adapter \
  --adapter .apple-agent-kit.json \
  --mode smoke \
  --json

python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  path/to/downloaded/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode smoke \
  --approval-ref opaque-smoke-env-20260705-gha \
  --json
```

The receipt validator returned `"ok": true`, `"result": "succeeded"`, and `"physical_device_actions": true`.

## Explicit Non-Goals

This proof did not run or publish:

- WDA/Appium
- product UI automation through WebDriver
- screenshots or screen recording
- raw accessibility tree collection
- raw device inventory publication
- raw install, launch, build, or preflight logs
- private account or production data flows

The strongest realistic failure mode was that the physical smoke lane might appear green after only readiness checks, or might prove install and launch by publishing raw device/app evidence. The proof addressed that with smoke-mode receipt validation requiring successful install and launch command exits, explicit `installAttempted` and `launchAttempted` booleans, privacy assertions, a single sanitized hashed artifact, and withheld raw evidence classes.
