# iOS Physical-Device WDA Proof - 2026-07-07

This record captures a sanitized proof that the Apple Agent Kit iOS physical-device lane can validate the explicit `wda` rung against a private iOS preview app without committing raw WDA session data, raw accessibility trees, device inventory, app identifiers, or local paths.

## What Was Proved

- The approved preview device was visible to physical-device tooling.
- WebDriverAgent was built, signed, installed, and served a reachable status endpoint for the approved preview device.
- A WDA session was created for the launched private preview app.
- Raw WDA source was fetched only to private temporary storage, reduced to a hash and sanitized identifier assertions, then withheld.
- The `wda` receipt validates with `wdaAttempted: true`, `privacy.screenshots: none`, `rawAccessibilityTrees: false`, and `raw-wda-session` withheld.

## Public-Safe Facts

- Public kit repository: `neonwatty/apple-agent-kit`
- Downstream repo class: private iOS preview app repository
- Receipt schema: `ios-physical-device/v1`
- Receipt kind: `ios-physical-device.receipt`
- Command mode: `wda`
- Run date: `2026-07-07`
- Approval reference class: opaque sanitized identifier

## WDA Proof Run

- Result: succeeded
- Device visibility: present
- WDA ready: true
- WDA session created: true
- Raw source bytes: 41249
- Raw source SHA-256: `c508bd29f868c9655b96a6c6a2df974e16e380e31cec75eb1739ab902b49dfa8`
- Sanitized evidence receipt bytes: 845
- Sanitized evidence receipt SHA-256: `215a9fe5f74096efe6d09451756d422ab7f1ee5bff7c630120182a61c3c244c8`
- Sanitized identifier checks: 4
- Sanitized identifier checks passed: 4
- Uploaded raw WDA artifacts: 0

## Validation

The private receipt validator returned:

- `ok`: true
- `result`: `succeeded`
- `physical_device_actions`: true
- verified artifact count: 0

Validation command class:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  path/to/private/wda.receipt.json \
  --adapter path/to/private/adapter.json \
  --mode wda \
  --approval-ref opaque-approval-ref \
  --verify-artifacts \
  --artifact-root path/to/private/artifacts \
  --json
```

## Withheld Evidence

- private adapter JSON
- raw WDA session data
- raw WDA source tree
- raw accessibility trees
- raw build, install, launch, and preflight logs
- raw device inventory
- private device identifiers
- signing team and provisioning details
- bundle identifier
- local filesystem paths
- screenshots

The strongest realistic failure mode was that WDA proof could expose raw app UI structure, private content, or device/session details. The proof addressed that with explicit `wda` mode validation, WDA opt-in receipt semantics, hash-only source evidence, sanitized identifier assertions, zero uploaded raw WDA artifacts, and withheld raw evidence classes.
