# iOS Physical-Device Accessibility Proof - 2026-07-07

This record captures a sanitized proof that the Apple Agent Kit iOS physical-device lane can validate the `accessibility` rung against a private iOS preview app without WDA/Appium, screenshots, raw runtime accessibility trees, raw logs, raw device inventory, or private adapter details.

## What Was Proved

- A private iOS preview app can be built, installed, and launched on the approved preview device.
- The accessibility rung can use approved sanitized source-level accessibility assertions without collecting raw runtime accessibility trees.
- The `accessibility` receipt validates with `wdaAttempted: false`, `privacy.screenshots: none`, `rawAccessibilityTrees: false`, `installAttempted: true`, and `launchAttempted: true`.

## Public-Safe Facts

- Public kit repository: `neonwatty/apple-agent-kit`
- Downstream repo class: private iOS preview app repository
- Receipt schema: `ios-physical-device/v1`
- Receipt kind: `ios-physical-device.receipt`
- Command mode: `accessibility`
- Run date: `2026-07-07`
- Approval reference class: opaque sanitized identifier

## Accessibility Proof Run

- Result: succeeded
- Build command exit: 0
- Install command exit: 0
- Launch command exit: 0
- Accessibility assertion command exit: 0
- Source-level accessibility identifier matches: 38
- Required approved identifiers checked: 4
- Required approved identifiers present: 4
- Raw runtime accessibility trees collected: 0
- WDA/Appium attempted for this rung: false
- Screenshots uploaded: 0

## Validation

The private receipt validator returned:

- `ok`: true
- `result`: `succeeded`
- `physical_device_actions`: true
- verified artifact count: 0

Validation command class:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  path/to/private/accessibility.receipt.json \
  --adapter path/to/private/adapter.json \
  --mode accessibility \
  --approval-ref opaque-approval-ref \
  --verify-artifacts \
  --artifact-root path/to/private/artifacts \
  --json
```

## Withheld Evidence

- private adapter JSON
- raw build, install, launch, and preflight logs
- raw source assertion output
- raw runtime accessibility trees
- raw device inventory
- private device identifiers
- signing team and provisioning details
- bundle identifier
- local filesystem paths
- screenshots

The strongest realistic failure mode was that accessibility proof could silently depend on WDA/raw accessibility trees or only prove static code without a real physical app run. The proof addressed that with physical build/install/launch command success, non-WDA accessibility assertion command success, four approved identifier assertions, no screenshots, no raw tree collection, and `accessibility` receipt validation.
