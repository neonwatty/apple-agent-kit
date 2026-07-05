# Apple Agent Kit Design

## Boundary

Apple Agent Kit is public and generic. It provides automation routines and agent instructions for Apple app repositories without encoding private app or infrastructure details.

Private adapters live outside this repo. They bind the public routines to a product by supplying paths, schemes, bundle identifiers, runner labels, device names, signing values, smoke profiles, and secret names.

## Architecture

The kit has four layers:

1. Skills: Codex-facing instructions that tell agents how to inspect, plan, run, verify, and hand off Apple automation work.
2. Scripts: Generic shell or Python helpers for Xcode environment inspection, result-bundle parsing, runner preflight, and evidence validation.
3. Templates: GitHub Actions, Makefile, adapter, and receipt templates.
4. Adapter contract: A small repo-local configuration file that maps generic concepts to private app values.

The v0 command entrypoint is `scripts/aak.py`. It is intentionally dependency-free and dry-run oriented:

- `inspect`
- `validate-adapter`
- `render-workflows`
- `check-xcode`
- `summarize-xcresult`
- `prepare-fixture-ui-smoke`
- `validate-fixture-ui-smoke-receipt`
- `validate-manual-remote-job`
- `validate-manual-remote-receipt`
- `prepare-ios-physical-device`
- `validate-ios-physical-device-receipt`

The device-free self-hosted Mac runner-health, macOS eligibility, and macOS fixture UI smoke templates render from `ci.macosRunnerLabels`. The iOS eligibility and iOS simulator fixture templates default to a hosted macOS runner from `ci.macosRunner`. Keep these separate from physical iOS runner labels so an eligibility check does not imply install, WDA, screenshots, app launch, UI smoke, simulator boot, or physical-device smoke.

The macOS and iOS simulator fixture UI smoke templates are manual-dispatch only. They read the private adapter from `APPLE_AGENT_KIT_ADAPTER_JSON`, require an exact `fixture-ui-smoke` approval input, remove any pre-existing receipt at the configured path, run the private fixture command, validate the receipt even after a failed smoke command, and upload adapter-allowlisted evidence only when receipt validation succeeds. This keeps failures diagnosable when the private command emits a valid failed receipt during the current run without bypassing the privacy gate. The iOS simulator lane uses `platforms.ios.simulatorDestination` and still forbids physical-device actions.

The iOS physical-device template is also manual-dispatch only. It reads the private adapter, requires an exact `ios-physical-device` approval input plus a private approval reference, prepares only the adapter-selected readiness or smoke command, removes stale receipts, validates the sanitized physical-device receipt, and uploads only adapter-allowlisted evidence whose hashes match. The first reusable rung is readiness proof; install, launch, WDA/Appium, screenshots, and UI smoke are separate private promotions.

Manual Remote PR Session is the first pull-based remote hardware contract. Its public workflow validates a PR/SHA request and uploads a job-request artifact. Private pollers and adapters make all execution decisions, including host acceptance, checkout path, command allowlist, app launch, Codex-session bridge, artifact policy, and receipt publication.

## Initial Skill Set

- `apple-agent-intake`: inspect an Apple repo and choose relevant automation tracks.
- `macos-ci-smoke`: build, test, coverage, and app-smoke patterns for macOS apps.
- `macos-runner-health`: self-hosted GUI runner preflight and cleanup.
- `ios-simulator-ci`: simulator build, test, and UI smoke checks.
- `ios-physical-device`: physical iPhone preflight, install, WDA/Appium readiness, and UI smoke.
- `macos-fixture-ui-smoke`: deterministic sterile fixture UI smoke with bounded logs, optional sterile screenshots, and privacy-safe receipts.
- `xcresult-proof`: parse `xcresult` bundles, summarize failures, coverage, and artifacts.
- `privacy-safe-evidence`: enforce evidence redaction and screenshot boundaries.
- `codex-autoreview`: perform a scoped Codex-native branch/PR closeout review before commit, PR, or merge.

## Adapter Model

The public kit reads a repo-local adapter file and validates that required values exist before running commands. The adapter is the only place that should name a product, a real device, a runner label, a team ID, or a secret.

The kit supports dry runs first. Commands that touch physical devices, install apps, start WDA, dispatch self-hosted workflows, or interact with host apps require explicit user approval in the calling workflow and private adapter binding. In v0, the public kit prepares and validates those contracts; private repos own the actual hardware action.

## Evidence Model

Every non-trivial automation run should emit a receipt. A receipt should include:

- timestamp
- host and Xcode summary
- adapter name and non-secret config summary
- command class
- result bundle path, if any
- artifact paths
- pass/fail classification
- strongest attempted disproof
- privacy assertions

Receipts must not include API keys, tokens, phone numbers, private message text, private URLs, raw accessibility trees from personal apps, or screenshots unless the adapter policy explicitly allows them.

## Validation Targets

The expected private validation path is:

1. Dry run against a sample repo.
2. macOS CI smoke on a sample Mac app.
3. macOS fixture UI smoke against a sterile app or demo mode.
4. iOS simulator smoke on a sample iOS app.
5. Self-hosted Mac runner preflight on a LAN Mac Mini, with no physical-device actions.
6. Physical iPhone readiness on a preview device, only after separate approval.
7. Physical iPhone smoke on a preview device, only after readiness receipts are repeatable and a separate approval covers install, launch, UI smoke, screenshots, or WDA/Appium.
8. Audit generated receipts for usefulness and leakage.
