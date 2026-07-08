# iOS Physical-Device Visual Proof - 2026-07-07

This record captures a sanitized proof that the Apple Agent Kit iOS physical-device lane can validate the `visual` rung against a private iOS preview app without committing the private adapter, device inventory, raw logs, raw accessibility trees, or screenshot content.

## What Was Proved

- A private iOS preview app can be built, installed, and launched on the approved preview device.
- A private sterile screenshot can be captured only as local runtime evidence, reduced to hash and byte count, and validated by the public AAK receipt contract.
- The `visual` receipt validates with `privacy.screenshots: sterile-only`, `rawAccessibilityTrees: false`, `installAttempted: true`, `launchAttempted: true`, and `wdaAttempted: false`.

## Public-Safe Facts

- Public kit repository: `neonwatty/apple-agent-kit`
- Downstream repo class: private iOS preview app repository
- Receipt schema: `ios-physical-device/v1`
- Receipt kind: `ios-physical-device.receipt`
- Command mode: `visual`
- Run date: `2026-07-07`
- Approval reference class: opaque sanitized identifier

## Visual Proof Run

- Result: succeeded
- Build command exit: 0
- Build output bytes: 116620
- Build output hash prefix: `ab852c92a170c0ae`
- Install command exit: 0
- Install output bytes: 449
- Install output hash prefix: `13f792886ed91808`
- Launch command exit: 0
- Launch output bytes: 201
- Launch output hash prefix: `a63560ef3131c4e8`
- Private sterile screenshot bytes: 321488
- Private sterile screenshot SHA-256: `7d7929378dc50ac958383ac54de4d71f27ebf93b56fa867cafca6ab3101bf1d2`
- Uploaded screenshot artifacts: 0

## Validation

The private receipt validator returned:

- `ok`: true
- `result`: `succeeded`
- `physical_device_actions`: true
- verified artifact count: 1
- verified artifact label: `sterile-screenshot-hash`

Validation command class:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  path/to/private/visual.receipt.json \
  --adapter path/to/private/adapter.json \
  --mode visual \
  --approval-ref opaque-approval-ref \
  --verify-artifacts \
  --artifact-root path/to/private/artifacts \
  --json
```

## Withheld Evidence

- private adapter JSON
- raw build, install, launch, and preflight logs
- raw device inventory
- private device identifiers
- signing team and provisioning details
- bundle identifier
- local filesystem paths
- screenshot file content
- raw accessibility trees

The strongest realistic failure mode was that the visual rung could pass by launch alone or by publishing a private screenshot. The proof addressed that with a validated `visual` receipt, successful build/install/launch command exits, a private screenshot reduced to hash and byte count, `sterile-only` screenshot policy, no uploaded screenshot content, and explicit withheld evidence classes.
