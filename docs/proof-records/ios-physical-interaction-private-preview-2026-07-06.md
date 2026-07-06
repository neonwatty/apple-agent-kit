# iOS Physical-Device Interaction Proof - 2026-07-06

This record captures a sanitized proof that the Apple Agent Kit iOS physical-device lane can promote from install-and-launch smoke to a focused physical-device interaction in a private iOS preview app repository. It records only public-safe receipt facts, command classes, counts, and evidence hashes.

## What Was Proved

- A private iOS app repo can pin a public Apple Agent Kit commit and consume the rendered `ios-physical-device` workflow with `mode: interaction`.
- The workflow can validate the private adapter, prepare an explicitly approved interaction command, run physical-device preflight, install and launch the approved preview app, run a focused XCTest UI interaction, validate the receipt, and upload only allowlisted sanitized artifacts.
- The interaction contract can prove a real app-side UI interaction without WDA/Appium, uploaded screenshots, raw accessibility trees, raw device inventory, raw XCTest output, raw result bundles, or private local paths.

## Public Pieces

- Public kit repository: `neonwatty/apple-agent-kit`
- Apple Agent Kit commit used by the private adapter: `87da2dcb617b41175dbb9688c626247b99af57b0`
- Downstream repo class: private iOS preview app repository
- Receipt schema: `ios-physical-device/v1`
- Receipt kind: `ios-physical-device.receipt`
- Command mode: `interaction`
- Run date: `2026-07-06`

## Private Pieces

- The downstream repository name, private PRs, runner labels, device name, device identifiers, signing setup, bundle identifier, local paths, approval context, raw preflight output, raw install output, raw launch output, raw XCTest output, and raw XCTest result bundle stayed private.
- Generated receipt and log artifacts were downloaded for validation but not committed.
- The approval reference was an opaque sanitized identifier.

## Interaction Proof Run

- Trigger: default-branch private workflow dispatch
- Result: succeeded
- Mode: interaction
- Workflow job duration: 60 seconds
- Receipt command window: `2026-07-06T17:43:09Z` to `2026-07-06T17:43:53Z`
- Command classes:
  - `ios-physical-readiness`: `succeeded`
  - `ios-physical-smoke`: `succeeded`
  - `ios-physical-interaction`: `succeeded`
- Observed event count: 8
- Sanitized artifact count: 1
- Sanitized log size: 521 bytes
- Sanitized log SHA-256: `230432e950020896f122a089ba9dbd97fec2952714aba095fe4b60b37dc43b28`
- Withheld evidence count: 7
- Withheld evidence classes:
  - raw preflight log
  - raw install and launch log
  - raw XCTest interaction log
  - raw XCTest result bundle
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
- `redactSecrets`: true

## Validation Commands

From the private app repo, using the public Apple Agent Kit checkout:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-adapter \
  --adapter .apple-agent-kit.json \
  --mode interaction \
  --json

python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  path/to/downloaded/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode interaction \
  --approval-ref opaque-interaction-20260706-gha \
  --json

shasum -a 256 path/to/downloaded/interaction.log
wc -c path/to/downloaded/interaction.log
```

The private workflow validated the receipt before artifact upload. After download, the receipt validator returned `"ok": true`, `"result": "succeeded"`, and `"physical_device_actions": true`. The downloaded sanitized log hash and byte count matched the receipt exactly.

## Explicit Non-Goals

This proof did not publish:

- WDA/Appium sessions
- product UI automation through WebDriver
- screenshots or screen recording
- raw accessibility tree collection
- raw device inventory
- raw XCTest logs or result bundles
- raw install, launch, build, or preflight logs
- private account or production data flows

The strongest realistic failure mode was that an interaction lane might pass after only launching the app, or might prove interaction by publishing raw physical-device evidence. The proof addressed that with interaction-mode receipt validation requiring a successful `ios-physical-interaction` command, explicit install and launch booleans, an app-side XCTest UI interaction, privacy assertions, one sanitized hashed artifact, and withheld raw evidence classes.
