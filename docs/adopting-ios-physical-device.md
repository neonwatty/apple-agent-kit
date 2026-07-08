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
    "labHealthCommand": "make ios-device-lab-health",
    "readinessCommand": "make ios-device-readiness",
    "smokeCommand": "make ios-device-smoke",
    "interactionCommand": "make ios-device-interaction",
    "visualCommand": "make ios-device-visual",
    "accessibilityCommand": "make ios-device-accessibility",
    "wdaCommand": "make ios-device-wda",
    "matrixCommand": "make ios-device-matrix",
    "wdaOptIn": true,
    "labHealthReceiptPath": "artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json",
    "receiptPath": "artifacts/ios-physical-device/ios-physical-device.receipt.json",
    "allowedEvidence": ["result-bundles", "hashes", "sterile-screenshots", "accessibility-assertions", "wda-session-assertions", "matrix-coverage"],
    "allowedArtifactGlobs": [
      "artifacts/ios-physical-device/ios-physical-device.receipt.json",
      "artifacts/ios-physical-device/*.log",
      "artifacts/ios-physical-device/*.xcresult",
      "artifacts/ios-physical-device/*.png"
    ]
  }
}
```

Adapters with a `physicalDevice` block must also set `ci.appleAgentKitRef` to a pinned Apple Agent Kit commit SHA. Do not run mutable `main` code on a self-hosted physical-device runner with private adapter secrets.

## Device-Lab Health Gate

Run the iOS device-lab health gate before deeper physical-device rungs when you need to prove the shared device lane is alive. The gate checks reusable lab conditions, not app behavior: Xcode availability, `devicectl` availability, approved alias resolution, unlocked state, Automation Mode readiness, and optional WDA process cleanup.

The private adapter provides `physicalDevice.labHealthCommand`. That command writes an `ios-device-lab-health/v1` receipt to `physicalDevice.labHealthReceiptPath` or, when that field is absent, to `artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json`.

Public lab-health receipts use sanitized aliases and booleans only. Do not upload screenshots, raw inventories, UDIDs, serial numbers, real device names, hostnames, local paths, process lists, WDA sessions, accessibility trees, private logs, account content, or app-specific smoke details.

The rendered `ios-physical-device.yml` workflow has `require_lab_health` enabled by default. When enabled, the workflow validates the lab-health adapter, prepares and runs the private lab-health command with the same approval reference as the physical-device dispatch, validates the lab-health receipt, requires `result: "succeeded"`, and only then prepares the selected physical-device command. This makes the lab-health proof fresh to the same workflow dispatch instead of relying on a stale external receipt.

Set `require_lab_health` to `false` only for an explicitly approved phased-adoption run where the private repo has not yet wired `physicalDevice.labHealthCommand`. Keep it enabled for promotion runs beyond local bring-up.

Before installing rendered workflows, run an adopter proof:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py prove-ios-physical-adopter \
  --adapter .apple-agent-kit.json \
  --repo . \
  --json
```

The default proof is hardware-free. It validates the generic, lab-health, and selected physical-device adapter contracts, renders workflows into scratch space, and asserts that `ios-physical-device.yml` keeps `require_lab_health` default-on, validates the lab-health receipt, requires lab-health success before physical command preparation, reuses the same approval reference, and scopes private environment values to private command steps.

For a private local dogfood run, add explicit approval and private execution:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py prove-ios-physical-adopter \
  --adapter .apple-agent-kit.json \
  --repo . \
  --mode readiness \
  --run-private \
  --approval-ref opaque-adopter-proof-001 \
  --json
```

The private run prepares and runs the lab-health command, validates the lab-health receipt, requires `result: "succeeded"`, then prepares and runs the selected physical-device command and validates its receipt and artifact hashes. Output stays sanitized to booleans, counts, command exit codes, receipt classes, and validation results; raw private command output should remain in private workspace artifacts.

Validate the lab-health adapter and receipt with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-device-lab-health-adapter \
  --adapter .apple-agent-kit.json \
  --json

python3 path/to/apple-agent-kit/scripts/aak.py prepare-ios-device-lab-health \
  --adapter .apple-agent-kit.json \
  --script /tmp/aak-ios-device-lab-health.sh \
  --approval ios-device-lab-health \
  --approval-ref opaque-lab-health-approval-001 \
  --json

bash /tmp/aak-ios-device-lab-health.sh

python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-device-lab-health-receipt \
  artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json \
  --adapter .apple-agent-kit.json \
  --approval-ref opaque-lab-health-approval-001 \
  --json
```

## Device Test Ladder

AAK uses `deviceTest.ios.ladder` as the public vocabulary for the iOS physical-device promotion ladder. It is optional, but recommended once a repo moves beyond readiness.

Current executable rungs are:

- `readiness`: maps to workflow `mode=readiness` and `physicalDevice.readinessCommand`
- `smoke`: maps to workflow `mode=smoke` and `physicalDevice.smokeCommand`
- `interaction`: maps to workflow `mode=interaction` and `physicalDevice.interactionCommand`
- `visual`: maps to workflow `mode=visual` and `physicalDevice.visualCommand` when screenshots are `sterile-only` and `physicalDevice.allowedEvidence` includes `sterile-screenshots`
- `accessibility`: maps to workflow `mode=accessibility` and `physicalDevice.accessibilityCommand` when `privacy.rawAccessibilityTrees` is `false` and `physicalDevice.allowedEvidence` includes `accessibility-assertions`
- `wda`: maps to workflow `mode=wda` and `physicalDevice.wdaCommand` only when `physicalDevice.wdaOptIn` is `true` and `physicalDevice.allowedEvidence` includes `wda-session-assertions`
- `matrix`: maps to workflow `mode=matrix` and `physicalDevice.matrixCommand` when `deviceTest.ios.matrix` declares alias-only device and OS metadata and `physicalDevice.allowedEvidence` includes `matrix-coverage`

The rendered `ios-physical-device.yml` workflow exposes only executable current rungs as dispatch choices. `validate-adapter` rejects a rung marked `executable` unless the adapter carries the command, policy, privacy, and rung-specific metadata required for that mode.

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
5. Dispatch the workflow manually, type `ios-physical-device`, choose `readiness`, keep `require_lab_health` enabled, and include a private approval reference.

The workflow validates the adapter, runs and validates the same-dispatch lab-health preflight when required, prepares the physical-device command only after lab health succeeds, checks Xcode readiness without product app action, removes pre-existing receipts at the configured paths, runs only private adapter commands, validates the physical-device receipt and adapter-allowlisted artifact hashes even after a failed physical command, and uploads only verified evidence.

If the private command needs signing, provisioning, build flags, product service credentials, or other app-specific environment, declare them in `physicalDevice.privateEnv` before rendering workflows. AAK renders those values only on private command steps, including `Run iOS device-lab health command` when lab health is required and `Run iOS physical-device command`. This keeps downstream workflows re-renderable without hardcoding app-specific secret names or runner assumptions into Apple Agent Kit.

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
- optional `deviceTest.rung: "interaction"` metadata when adopters want receipts to name the ladder rung explicitly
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

## Visual Promotion

Visual is the next rung after interaction. It proves the approved preview app was installed, launched, and reached one approved sterile visual state without publishing personal screenshots, raw accessibility trees, raw device inventories, raw logs, or account content.

The private adapter must add:

```json
{
  "privacy": {
    "screenshots": "sterile-only"
  },
  "physicalDevice": {
    "visualCommand": "scripts/aak-ios-physical-visual.sh",
    "allowedEvidence": ["result-bundles", "hashes", "sterile-screenshots"]
  }
}
```

The visual receipt must use `mode: "visual"` and, when `result: "succeeded"`, must include:

- `installAttempted: true`
- `launchAttempted: true`
- `wdaAttempted: false`
- optional `deviceTest.rung: "visual"` metadata when adopters want receipts to name the ladder rung explicitly
- a successful command with `class: "ios-physical-visual"`
- `approved-app-installed`, `approved-app-launched`, and `approved-sterile-visual-attested` in `evidence.expectedEvents`
- `privacy.screenshots: "sterile-only"`
- `privacy.rawAccessibilityTrees: false`
- `sterile-screenshots` in `evidence.withheld` when the proof uses a no-upload visual attestation

Validate a visual receipt with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode visual \
  --approval-ref opaque-visual-approval-001 \
  --verify-artifacts \
  --json
```

## Accessibility Promotion

Accessibility is the next rung after visual policy. It proves the approved preview app was installed, launched, and passed approved sanitized accessibility assertions without publishing raw accessibility trees, screenshots, raw device inventories, raw logs, or account content.

The private adapter must add:

```json
{
  "privacy": {
    "rawAccessibilityTrees": false
  },
  "physicalDevice": {
    "accessibilityCommand": "scripts/aak-ios-physical-accessibility.sh",
    "allowedEvidence": ["result-bundles", "hashes", "accessibility-assertions"]
  }
}
```

The accessibility receipt must use `mode: "accessibility"` and, when `result: "succeeded"`, must include:

- `installAttempted: true`
- `launchAttempted: true`
- `wdaAttempted: false`
- optional `deviceTest.rung: "accessibility"` metadata when adopters want receipts to name the ladder rung explicitly
- a successful command with `class: "ios-physical-accessibility"`
- `approved-app-installed`, `approved-app-launched`, and `approved-accessibility-assertions-checked` in `evidence.expectedEvents`
- `privacy.screenshots: "none"`
- `privacy.rawAccessibilityTrees: false`
- `raw-accessibility-trees` in `evidence.withheld`

Validate an accessibility receipt with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode accessibility \
  --approval-ref opaque-accessibility-approval-001 \
  --verify-artifacts \
  --json
```

## WDA/Appium Promotion

WDA/Appium is an explicit opt-in rung after accessibility policy. It proves the approved preview app was installed, launched, and exercised through an approved WDA/Appium session without publishing raw session logs, raw accessibility trees, screenshots, raw device inventories, or account content.

The private adapter must add:

```json
{
  "physicalDevice": {
    "wdaCommand": "scripts/aak-ios-physical-wda.sh",
    "wdaOptIn": true,
    "allowedEvidence": ["result-bundles", "hashes", "wda-session-assertions"]
  }
}
```

The WDA receipt must use `mode: "wda"` and, when `result: "succeeded"`, must include:

- `installAttempted: true`
- `launchAttempted: true`
- `wdaAttempted: true`
- optional `deviceTest.rung: "wda"` metadata when adopters want receipts to name the ladder rung explicitly
- a successful command with `class: "ios-physical-wda"`
- `approved-app-installed`, `approved-app-launched`, and `approved-wda-session-attested` in `evidence.expectedEvents`
- `privacy.screenshots: "none"`
- `privacy.rawAccessibilityTrees: false`
- `raw-wda-session` in `evidence.withheld`

Validate a WDA receipt with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode wda \
  --approval-ref opaque-wda-approval-001 \
  --verify-artifacts \
  --json
```

## Matrix Promotion

Matrix is the next rung after explicit WDA/Appium policy when a team wants to prove approved device and OS alias coverage without publishing real inventories, device names, OS build strings, UDIDs, serial numbers, runner details, screenshots, raw accessibility trees, or raw WDA session evidence.

The private adapter must add:

```json
{
  "physicalDevice": {
    "matrixCommand": "scripts/aak-ios-physical-matrix.sh",
    "allowedEvidence": ["result-bundles", "hashes", "matrix-coverage"]
  },
  "deviceTest": {
    "ios": {
      "matrix": {
        "deviceAliases": ["preview-primary", "preview-secondary"],
        "osVersionAliases": ["ios-current", "ios-previous"],
        "minimumDeviceCount": 2,
        "minimumOSVersionCount": 2
      }
    }
  }
}
```

The matrix receipt must use `mode: "matrix"` and, when `result: "succeeded"`, must include:

- `installAttempted: true`
- `launchAttempted: true`
- `wdaAttempted: false`
- optional `deviceTest.rung: "matrix"` metadata when adopters want receipts to name the ladder rung explicitly
- a successful command with `class: "ios-physical-matrix"`
- `approved-app-installed`, `approved-app-launched`, and `approved-device-matrix-covered` in `evidence.expectedEvents`
- `privacy.screenshots: "none"`
- `privacy.rawAccessibilityTrees: false`
- `raw-device-inventory` in `evidence.withheld`
- a `matrix` block whose counts match the covered alias lists

Validate a matrix receipt with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode matrix \
  --approval-ref opaque-matrix-approval-001 \
  --verify-artifacts \
  --json
```

## Privacy Rules

- The public repo must never contain the real device name, UDID, serial number, host identity, signing team, runner label, local path, or private command inventory.
- `privacy.rawAccessibilityTrees` must be `false`.
- `privacy.redactSecrets` must be `true`.
- `privacy.screenshots` must be `none` for readiness, smoke, interaction, accessibility, WDA/Appium, and matrix. Use `sterile-only` only for approved fixture, demo, or visual-rung surfaces.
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
