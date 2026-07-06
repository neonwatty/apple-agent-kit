# Adopting iOS Physical Device

The iOS physical-device lane is the first hardware proof after simulator fixture smoke is repeatable. It is manual-dispatch only, adapter-gated, and intended for an approved preview device in a private repo.

Use this lane only after iOS eligibility and simulator proof pass. Do not use it for broad device exploration, live-account screenshots, raw accessibility trees, WDA/Appium sessions, or production-device testing until the private adapter explicitly allows that scope.

## Adapter Fields

The private adapter must include an iOS platform with a private physical device binding and a `physicalDevice` block:

```json
{
  "platforms": {
    "ios": {
      "project": "App.xcodeproj",
      "scheme": "AppPreview",
      "physicalDeviceName": "Preview iPhone",
      "bundleIdentifier": "com.example.app.preview"
    }
  },
  "physicalDevice": {
    "deviceAlias": "preview-iphone",
    "readinessCommand": "make ios-device-readiness",
    "smokeCommand": "make ios-device-smoke",
    "receiptPath": "artifacts/ios-physical-device/ios-physical-device.receipt.json",
    "allowedEvidence": ["result-bundles", "hashes"],
    "allowedArtifactGlobs": [
      "artifacts/ios-physical-device/ios-physical-device.receipt.json",
      "artifacts/ios-physical-device/*.log",
      "artifacts/ios-physical-device/*.xcresult"
    ]
  }
}
```

Adapters with a `physicalDevice` block must also set `ci.appleAgentKitRef` to a pinned Apple Agent Kit commit SHA. Do not run mutable `main` code on a self-hosted physical-device runner with private adapter secrets.

`prepare-ios-physical-device` exports:

- `AAK_PHYSICAL_MODE`
- `AAK_PHYSICAL_DEVICE_ALIAS`
- `AAK_PHYSICAL_DEVICE_NAME`
- `AAK_PHYSICAL_BUNDLE_ID`
- `AAK_PHYSICAL_RECEIPT_PATH`
- `AAK_PHYSICAL_APPROVAL_REF`

The private command must create the receipt at `physicalDevice.receiptPath` and the receipt must validate with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py prepare-ios-physical-device \
  --adapter .apple-agent-kit.json \
  --script /tmp/aak-ios-physical-device.sh \
  --approval ios-physical-device \
  --approval-ref private-approval-001 \
  --mode readiness \
  --json

python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --verify-artifacts \
  --json
```

Start with `--mode readiness`. A readiness command should prove Xcode and `devicectl` availability, resolve only the approved device, check lock/readiness state, and write a sanitized receipt. It should not install, launch, start WDA/Appium, run UI tests, or capture screenshots.

Promote to `--mode smoke` only after readiness receipts are repeatable. A smoke command may install, launch, or test the app only when that action is explicitly represented in the receipt and approved by the private adapter.

The receipt must include the selected `mode`. Workflow validation passes both the dispatch mode and approval reference into `validate-ios-physical-device-receipt`; mismatches fail before receipt or evidence upload. Approval references must be opaque sanitized identifiers, not URLs, ticket titles, account names, or prose.

## Workflow Installation

1. Render templates from the private adapter.
2. Review `ios-physical-device.yml`.
3. Copy it into `.github/workflows/ios-physical-device.yml`.
4. Store the private adapter in `APPLE_AGENT_KIT_ADAPTER_JSON`.
5. Dispatch the workflow manually, type `ios-physical-device`, choose `readiness`, and include a private approval reference.

The workflow validates the adapter, prepares the physical-device command, checks Xcode readiness without device action, removes any pre-existing receipt at the configured path, runs only the private adapter command, validates the receipt and adapter-allowlisted artifact hashes even after a failed command, and uploads only verified evidence.

If the private command needs signing, provisioning, build flags, product service credentials, or other app-specific environment, declare them in `physicalDevice.privateEnv` before rendering workflows. AAK renders those values only on the `Run iOS physical-device command` step. This keeps downstream workflows re-renderable without hardcoding app-specific secret names or runner assumptions into Apple Agent Kit.

Example:

```json
{
  "physicalDevice": {
    "privateEnv": {
      "EXAMPLE_SIGNING_TEAM": "${{ secrets.EXAMPLE_SIGNING_TEAM }}",
      "EXAMPLE_XCODEBUILD_EXTRA_ARGS": "-allowProvisioningUpdates"
    }
  }
}
```

## Adapter Contract Guard

Validate the private physical-device adapter contract before dispatching readiness:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-adapter \
  --adapter .apple-agent-kit.json \
  --mode readiness \
  --json
```

The manual workflow runs this guard before preparing the physical-device command. If it fails in GitHub Actions after local success, refresh the private `APPLE_AGENT_KIT_ADAPTER_JSON` secret from the current private adapter. That failure means the workflow received stale or incomplete private adapter JSON; device automation has not already started.

## Smoke Promotion

Readiness proves Xcode availability, `devicectl` availability, approved device resolution, unlocked state, and Automation Mode without installing or launching the app.

Smoke may install and launch the approved preview app on the approved preview device when the private adapter and opaque approval reference allow it. Smoke still rejects WDA/Appium attempts, screenshots, raw accessibility trees, raw device inventories, device identifiers, host identifiers, account content, and private local paths.

Validate a smoke receipt with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode smoke \
  --approval-ref opaque-smoke-approval-001 \
  --verify-artifacts \
  --json
```

## Interaction Promotion

Interaction is the next rung after install/launch smoke. It proves the approved preview app was installed, launched, and reached one approved private interaction marker without promoting to WDA/Appium, screenshots, raw accessibility trees, raw device inventories, raw logs, or account-content capture.

The private adapter must add:

```json
{
  "physicalDevice": {
    "interactionCommand": "scripts/aak-ios-physical-interaction.sh"
  }
}
```

The interaction receipt must use `mode: "interaction"` and, when `result: "succeeded"`, must include:

- `installAttempted: true`
- `launchAttempted: true`
- `wdaAttempted: false`
- a successful command with `class: "ios-physical-interaction"`
- `approved-app-installed`, `approved-app-launched`, and `approved-app-interacted` in `evidence.expectedEvents`
- `privacy.screenshots: "none"`
- `privacy.rawAccessibilityTrees: false`

Validate an interaction receipt with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode interaction \
  --approval-ref opaque-interaction-approval-001 \
  --verify-artifacts \
  --json
```

## Privacy Rules

- The public repo must never contain the real device name, UDID, serial number, host identity, signing team, runner label, local path, or private command inventory.
- `privacy.rawAccessibilityTrees` must be `false`.
- `privacy.redactSecrets` must be `true`.
- `privacy.screenshots` must be `none` for readiness. Use `sterile-only` only for approved fixture or demo surfaces.
- Artifact paths must be relative and sanitized.
- Raw device inventories, raw logs, screenshots, and accessibility trees stay private unless an adapter policy explicitly allows sterile evidence.

## Promotion Gate

Do not promote readiness into physical smoke until:

- The same readiness receipt passes on the default branch.
- The receipt records explicit private approval.
- The approved device alias resolves without publishing device identifiers.
- The device is unlocked and ready according to the private command.
- Receipt artifact paths, hashes, and sizes verify locally against the adapter allowlist.
- The receipt states whether install, launch, WDA, UI tests, screenshots, and raw inventories were attempted.
