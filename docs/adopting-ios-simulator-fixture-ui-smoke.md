# Adopting iOS Simulator Fixture UI Smoke

The iOS simulator fixture UI smoke lane is the first iOS GUI proof after eligibility. It is manual-dispatch only, adapter-gated, and intended for sterile fixture apps, demo modes, or test-only simulator surfaces.

Use this lane after iOS CI eligibility passes. Do not use it for personal devices, live accounts, production data, broad app exploration, WDA/Appium sessions, or physical-device work.

## Adapter Fields

The private adapter must include an iOS platform with a simulator destination and the shared fixture automation block:

```json
{
  "platforms": {
    "ios": {
      "project": "App.xcodeproj",
      "scheme": "AppPreview",
      "simulatorDestination": "platform=iOS Simulator,name=iPhone 16"
    }
  },
  "automation": {
    "fixtureBundleIdentifier": "com.example.app.fixture",
    "fixtureSmokeCommand": "make fixture-ui-smoke",
    "logSubsystem": "com.example.app.fixture",
    "allowedEvidence": ["logs", "result-bundles"],
    "fixtureReceiptPath": "artifacts/fixture-ui-smoke/fixture-ui-smoke.receipt.json",
    "allowedArtifactGlobs": [
      "artifacts/fixture-ui-smoke/fixture-ui-smoke.receipt.json",
      "artifacts/fixture-ui-smoke/*.log",
      "artifacts/fixture-ui-smoke/*.xcresult"
    ]
  }
}
```

`prepare-fixture-ui-smoke --platform ios` exports:

- `AAK_FIXTURE_PLATFORM=ios`
- `AAK_FIXTURE_SIMULATOR_DESTINATION`
- `AAK_FIXTURE_RECEIPT_PATH`
- `AAK_FIXTURE_BUNDLE_ID`
- `AAK_FIXTURE_LOG_SUBSYSTEM`

The private command must create the receipt at `automation.fixtureReceiptPath` and the receipt must validate with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py prepare-fixture-ui-smoke \
  --adapter .apple-agent-kit.json \
  --script /tmp/aak-ios-fixture-smoke.sh \
  --approval fixture-ui-smoke \
  --platform ios \
  --json

python3 path/to/apple-agent-kit/scripts/aak.py validate-fixture-ui-smoke-receipt \
  artifacts/fixture-ui-smoke/fixture-ui-smoke.receipt.json \
  --adapter .apple-agent-kit.json \
  --platform ios \
  --verify-artifacts \
  --json
```

Use `hash-artifact` when writing receipt metadata for logs, summaries, screenshots, or `.xcresult` bundles:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py hash-artifact \
  artifacts/fixture-ui-smoke/fixture.xcresult \
  --json
```

For files, the reported `sha256` is the file SHA-256. For directories such as `.xcresult`, AAK reports a deterministic manifest hash over sorted contained file paths, file sizes, and file hashes. Keep the raw result bundle private or upload it only through an adapter-allowlisted artifact path; the receipt should publish only the relative path, hash, size, and sanitized summary counts.

When the private fixture command runs XCTest or XCUITest, assert the result bundle before writing the final receipt:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py assert-xcresult \
  --path artifacts/fixture-ui-smoke/fixture.xcresult \
  --expect-test testFixtureViewAppears \
  --require-success \
  --json
```

This catches the false-positive case where `xcodebuild` exits successfully but the intended UI smoke method did not execute.

Use the exact XCTest method name or full XCTest identifier that the private smoke command runs. AAK matches exact `xcresulttool` path components from fields such as `name`, `nodeIdentifier`, and `nodeIdentifierURL`; it should not rely on loose substring matching.

Before dispatching the workflow, verify the configured simulator destination without booting or touching devices:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py check-xcode \
  --adapter .apple-agent-kit.json \
  --platform ios \
  --require-simulator-destination \
  --json
```

The destination may use either `name=` or `id=`. The destination summary reports only privacy-safe booleans and counts, such as whether a matching simulator is available. It does not publish simulator names, UDIDs, host paths, screenshots, or raw device inventories.

Use `templates/fixture-ui-smoke-command.example.sh` as the receipt-writing scaffold. For iOS, replace the marked probe section with deterministic simulator build/install/launch or XCTest UI steps against the fixture app only.

## Workflow Installation

1. Render templates from the private adapter.
2. Review `ios-simulator-fixture-ui-smoke.yml`.
3. Copy it into `.github/workflows/ios-simulator-fixture-ui-smoke.yml`.
4. Store the private adapter in `APPLE_AGENT_KIT_ADAPTER_JSON`.
5. Dispatch the workflow manually and type `fixture-ui-smoke` in the approval input.

The workflow validates the adapter, prepares the fixture command for `platform=ios`, checks Xcode readiness, removes any pre-existing receipt at the configured path, runs only the private fixture command, validates the fixture receipt and its adapter-allowlisted artifact hashes even after a failed smoke command, asserts the simulator boundary when the receipt is valid, always uploads the receipt for diagnosis when the path is known, and uploads only verified receipt artifacts that are also covered by the adapter allowlist. A failed smoke can still publish diagnostic evidence when the private command writes a valid privacy-safe failed receipt during that run.

## Privacy Rules

- `privacy.rawAccessibilityTrees` must be `false`.
- `privacy.redactSecrets` must be `true`.
- `privacy.screenshots` must be `none` or `sterile-only`.
- Artifact paths must be relative and sanitized.
- Receipt artifact paths must be literal paths, not glob patterns.
- Artifact hashes and sizes must match the files or directories produced during the run.
- Keep raw simulator logs, full UI trees, result bundle internals, host paths, and account content out of public receipts.

## Promotion Gate

Do not promote from simulator fixture smoke to physical-device automation until:

- The same fixture receipt passes on the default branch.
- The configured simulator destination is available according to `check-xcode --adapter ... --require-simulator-destination --json`.
- The expected fixture events are present in logs or result bundles.
- Receipt artifact paths, hashes, and sizes verify locally against the adapter allowlist with `validate-fixture-ui-smoke-receipt --adapter .apple-agent-kit.json --platform ios --verify-artifacts`.
- The receipt states `adapter.platform` is `ios`.
- Physical-device actions are explicitly excluded.
- Any screenshots are sterile and adapter-allowlisted.
