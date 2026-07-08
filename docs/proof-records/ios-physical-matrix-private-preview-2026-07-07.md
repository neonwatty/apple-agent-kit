# iOS Physical-Device Matrix Proof - 2026-07-07

This record captures a sanitized proof that the Apple Agent Kit iOS physical-device lane can validate the `matrix` rung with alias-only device and OS coverage metadata against a private iOS preview app.

## What Was Proved

- A private iOS preview app can be built, installed, and launched on the approved preview device before matrix coverage is asserted.
- Matrix coverage can be represented with sanitized aliases and counts only.
- Raw device inventory, device identifiers, OS build strings, raw logs, screenshots, raw accessibility trees, and private adapter values can stay out of the public tree.
- The `matrix` receipt validates with `wdaAttempted: false`, `privacy.screenshots: none`, `rawAccessibilityTrees: false`, and `raw-device-inventory` withheld.

## Public-Safe Facts

- Public kit repository: `neonwatty/apple-agent-kit`
- Downstream repo class: private iOS preview app repository
- Receipt schema: `ios-physical-device/v1`
- Receipt kind: `ios-physical-device.receipt`
- Command mode: `matrix`
- Run date: `2026-07-07`
- Approval reference class: opaque sanitized identifier

## Matrix Proof Run

- Result: succeeded
- Build command exit: 0
- Install command exit: 0
- Launch command exit: 0
- Covered device aliases: 1
- Covered OS version aliases: 1
- Raw device inventory artifacts uploaded: 0
- Screenshots uploaded: 0
- Raw accessibility trees uploaded: 0

The validated matrix block reported:

- `deviceAliasCount`: 1
- `osVersionAliasCount`: 1
- `coveredDeviceAliases`: alias-only
- `coveredOSVersionAliases`: alias-only

## Validation

The private receipt validator returned:

- `ok`: true
- `result`: `succeeded`
- `physical_device_actions`: true
- verified artifact count: 0

Validation command class:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  path/to/private/matrix.receipt.json \
  --adapter path/to/private/adapter.json \
  --mode matrix \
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
- OS build strings
- signing team and provisioning details
- bundle identifier
- local filesystem paths
- screenshots
- raw accessibility trees

The strongest realistic failure mode was that matrix proof could leak real device inventory or OS build details. The proof addressed that with alias-only matrix metadata, positive alias counts, successful build/install/launch command exits, `matrix` receipt validation, no WDA attempt, and explicit `raw-device-inventory` withholding.
