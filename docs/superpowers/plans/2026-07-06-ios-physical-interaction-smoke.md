# iOS Physical-Device Interaction Smoke Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a privacy-safe iOS physical-device `interaction` mode that proves an approved preview app did more than install and launch, without WDA/Appium, screenshots, raw accessibility trees, raw device inventories, or raw logs.

**Architecture:** Keep the public Apple Agent Kit contract generic: AAK validates and renders an `interactionCommand`, validates an `ios-physical-device/v1` interaction receipt, and documents the privacy boundary. Private app repos own the actual interaction probe and may prove a sanitized marker such as a foreground process observation, approved app health event, or private log marker, but only publish counts, command classes, hashes, and withheld-evidence classes. `readiness` and `smoke` remain unchanged rungs; `interaction` is a new explicit mode.

**Tech Stack:** Python 3 standard library, JSON Schema, GitHub Actions workflow templates, private Bash command adapters, sanitized receipt artifacts.

---

## File Structure

- Modify `scripts/aak.py`: add `interaction` mode plumbing, `physicalDevice.interactionCommand`, parser choices, receipt validation policy, and JSON summaries.
- Modify `schemas/ios-physical-device.receipt.schema.json`: add `interaction` mode and conditional policy.
- Create `templates/ios-physical-device-interaction.receipt.example.json`: sterile public interaction receipt fixture.
- Modify `templates/adapter.example.json`: add generic `interactionCommand`.
- Modify `templates/github-actions/ios-physical-device.yml`: add `interaction` workflow input option.
- Modify `scripts/validate-release.py`: add failing-first coverage for adapter validation, workflow rendering, receipt fixture validation, schema policy parity, and false positives.
- Modify `docs/adopting-ios-physical-device.md`: document interaction promotion and privacy rules.
- Modify `docs/adapter-contract.md`: document `physicalDevice.interactionCommand`.
- Modify `docs/proof-records/index.md` only after dogfood succeeds and a sanitized proof record is added.
- Create `docs/proof-records/ios-physical-interaction-private-preview-${RUN_DATE}.md` only after dogfood succeeds.
- Do not commit private downstream app adapter values, runner labels, device names, bundle identifiers, signing teams, screenshots, raw logs, raw accessibility trees, raw device inventories, private URLs, local paths, or real receipt artifacts to Apple Agent Kit.

### Task 1: Add `interactionCommand` Adapter Contract

**Files:**
- Modify: `scripts/validate-release.py`
- Modify: `scripts/aak.py`
- Modify: `templates/adapter.example.json`

- [ ] **Step 1: Write the failing adapter tests**

In `scripts/validate-release.py`, inside `check_cli()` after the current `prepare-ios-physical-device --mode readiness` block, add:

```python
    with tempfile.TemporaryDirectory(prefix="aak-physical-interaction-prepare-") as interaction_output:
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-physical-device",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(interaction_output) / "ios-physical-interaction.sh"),
            "--approval",
            "ios-physical-device",
            "--approval-ref",
            "example-approval-001",
            "--mode",
            "interaction",
            "--json",
        ])
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_interaction_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"].pop("interactionCommand", None)
        json.dump(modified, missing_interaction_adapter)
        missing_interaction_adapter.flush()
        missing_interaction = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_interaction_adapter.name,
                "--mode",
                "interaction",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_interaction.returncode == 0:
        fail("physical-device interaction mode must require adapter.physicalDevice.interactionCommand")
```

- [ ] **Step 2: Run the failing tests**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because argparse rejects `--mode interaction` or the adapter validator does not know `interactionCommand`.

- [ ] **Step 3: Extend adapter validation**

In `scripts/aak.py`, update the `physical_device` allowed-key set in `validate_adapter_data()`:

```python
            allowed = {
                "deviceAlias",
                "readinessCommand",
                "smokeCommand",
                "interactionCommand",
                "receiptPath",
                "allowedEvidence",
                "allowedArtifactGlobs",
                "privateEnv",
            }
```

Update the non-empty string validation tuple:

```python
            for key in ("deviceAlias", "readinessCommand", "smokeCommand", "interactionCommand", "receiptPath"):
                value = physical_device.get(key)
                if value is not None and (not isinstance(value, str) or not value):
                    errors.append(f"adapter.physicalDevice.{key} must be a non-empty string when present")
```

- [ ] **Step 4: Extend physical-device planning**

In `build_ios_physical_device_plan()`, change the mode set and command selection to:

```python
    if mode not in {"readiness", "smoke", "interaction", "receipt"}:
        errors.append("mode must be readiness, smoke, interaction, or receipt")
```

Replace the command-field block with:

```python
    readiness_command = physical.get("readinessCommand")
    smoke_command = physical.get("smokeCommand")
    interaction_command = physical.get("interactionCommand")
    command = ""
    command_field = {
        "readiness": "readinessCommand",
        "smoke": "smokeCommand",
        "interaction": "interactionCommand",
    }.get(mode, "readinessCommand")
    if mode == "readiness":
        command = require_string(physical, "readinessCommand", errors, "adapter.physicalDevice")
    elif mode == "smoke":
        command = require_string(physical, "smokeCommand", errors, "adapter.physicalDevice")
    elif mode == "interaction":
        command = require_string(physical, "interactionCommand", errors, "adapter.physicalDevice")
    else:
        command = readiness_command if isinstance(readiness_command, str) else ""
        command_field = "readinessCommand"

    for key, value in (
        ("readinessCommand", readiness_command),
        ("smokeCommand", smoke_command),
        ("interactionCommand", interaction_command),
    ):
        if value is not None and (not isinstance(value, str) or not value):
            errors.append(f"adapter.physicalDevice.{key} must be a non-empty string when present")
```

Update the returned action boolean:

```python
            "physical_device_actions": mode in {"readiness", "smoke", "interaction"},
```

- [ ] **Step 5: Extend CLI mode choices**

In `build_parser()` in `scripts/aak.py`, update both physical-device parser choices from `["readiness", "smoke"]` to:

```python
choices=["readiness", "smoke", "interaction"]
```

The affected parsers are `validate-ios-physical-device-adapter` and `prepare-ios-physical-device`.

- [ ] **Step 6: Update public example adapter**

In `templates/adapter.example.json`, add the generic command beside `smokeCommand`:

```json
    "interactionCommand": "make ios-device-interaction",
```

- [ ] **Step 7: Run the focused checks**

Run:

```bash
python3 scripts/aak.py validate-ios-physical-device-adapter --adapter templates/adapter.example.json --mode interaction --json
python3 scripts/aak.py prepare-ios-physical-device --adapter templates/adapter.example.json --script /tmp/aak-ios-physical-interaction.sh --approval ios-physical-device --approval-ref example-approval-001 --mode interaction --json
python3 scripts/validate-release.py
```

Expected: all pass.

- [ ] **Step 8: Commit**

```bash
git add scripts/aak.py scripts/validate-release.py templates/adapter.example.json
git commit -m "feat: add iOS physical interaction command"
```

### Task 2: Add Interaction Receipt Policy

**Files:**
- Modify: `scripts/validate-release.py`
- Modify: `scripts/aak.py`
- Modify: `schemas/ios-physical-device.receipt.schema.json`
- Create: `templates/ios-physical-device-interaction.receipt.example.json`

- [ ] **Step 1: Create the sterile interaction receipt fixture**

Create `templates/ios-physical-device-interaction.receipt.example.json`:

```json
{
  "schemaVersion": "ios-physical-device/v1",
  "kind": "ios-physical-device.receipt",
  "adapter": {
    "name": "example-preview",
    "platform": "ios"
  },
  "startedAt": "2026-07-06T00:00:00Z",
  "completedAt": "2026-07-06T00:02:00Z",
  "result": "succeeded",
  "mode": "interaction",
  "approval": {
    "mode": "explicit-private-approval",
    "approvalRef": "example-approval-001"
  },
  "target": {
    "deviceAlias": "preview-iphone",
    "bundleIdentifier": "com.example.app.preview",
    "physicalDeviceActions": true,
    "installAttempted": true,
    "launchAttempted": true,
    "wdaAttempted": false
  },
  "preflight": {
    "xcodeAvailable": true,
    "devicectlAvailable": true,
    "deviceResolved": true,
    "deviceLocked": false,
    "automationModeReady": true
  },
  "commands": [
    {
      "id": "physical-interaction-preflight",
      "class": "ios-physical-readiness",
      "summary": "Checked approved preview-device readiness before interaction smoke",
      "durationSeconds": 4,
      "exitCode": 0,
      "result": "succeeded"
    },
    {
      "id": "physical-interaction-install-launch",
      "class": "ios-physical-smoke",
      "summary": "Installed and launched approved preview app before interaction smoke",
      "durationSeconds": 24,
      "exitCode": 0,
      "result": "succeeded"
    },
    {
      "id": "physical-interaction-marker",
      "class": "ios-physical-interaction",
      "summary": "Observed an approved sanitized interaction marker without WDA, screenshots, or raw accessibility capture",
      "durationSeconds": 6,
      "exitCode": 0,
      "result": "succeeded"
    }
  ],
  "evidence": {
    "expectedEvents": [
      "xcode-available",
      "devicectl-available",
      "approved-device-resolved",
      "device-unlocked",
      "automation-mode-ready",
      "approved-app-installed",
      "approved-app-launched",
      "approved-app-interacted"
    ],
    "observedEventCount": 8,
    "artifacts": [
      {
        "label": "sanitized-physical-interaction-log",
        "path": "artifacts/ios-physical-device/interaction.log",
        "sha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        "sizeBytes": 896
      }
    ],
    "withheld": [
      {
        "label": "raw-preflight-log",
        "reason": "raw preflight output can include device names, host paths, signing identities, and private identifiers"
      },
      {
        "label": "raw-install-launch-log",
        "reason": "raw install and launch output can include app paths, device metadata, and private identifiers"
      },
      {
        "label": "raw-interaction-log",
        "reason": "raw interaction evidence can include private app, account, device, or local path details"
      },
      {
        "label": "raw-device-inventory",
        "reason": "device inventories can include private identifiers"
      },
      {
        "label": "screenshots",
        "reason": "physical-device interaction proof does not require screenshots"
      },
      {
        "label": "raw-accessibility-trees",
        "reason": "raw accessibility trees can include private app and account content"
      }
    ]
  },
  "privacy": {
    "screenshots": "none",
    "rawAccessibilityTrees": false,
    "redactSecrets": true,
    "assertions": [
      "The approved preview app was installed, launched, and interacted with only when the interaction command succeeded.",
      "No WDA or Appium session was attempted.",
      "No screenshot or raw accessibility tree was captured.",
      "Raw device inventory, preflight logs, install-launch logs, and interaction logs were withheld."
    ]
  },
  "strongestAttemptedDisproof": "Checked approved device readiness, lock state, Automation Mode readiness, install and launch success, approved interaction marker success, no WDA, no screenshots, no raw accessibility capture, adapter target match, expected interaction events, command exit codes, and artifact hash validation."
}
```

- [ ] **Step 2: Add failing release validation for interaction receipts**

In `scripts/validate-release.py`, add the new fixture to `REQUIRED_FILES`:

```python
    "templates/ios-physical-device-interaction.receipt.example.json",
```

In `check_cli()`, after the existing smoke receipt validation block, add:

```python
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-physical-device-receipt",
        "templates/ios-physical-device-interaction.receipt.example.json",
        "--adapter",
        "templates/adapter.example.json",
        "--mode",
        "interaction",
        "--approval-ref",
        "example-approval-001",
        "--json",
    ])
    physical_interaction_receipt = load_json("templates/ios-physical-device-interaction.receipt.example.json")
    interaction_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_interaction_receipt)
    if interaction_schema_errors:
        fail("physical-device interaction fixture must satisfy interaction schema policy: " + "; ".join(interaction_schema_errors))
```

Add false-positive checks after the current smoke false-positive checks:

```python
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_interaction_events:
        modified = json.loads(json.dumps(physical_interaction_receipt))
        modified["evidence"]["expectedEvents"] = [
            event
            for event in modified["evidence"]["expectedEvents"]
            if event != "approved-app-interacted"
        ]
        modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
        json.dump(modified, bad_interaction_events)
        bad_interaction_events.flush()
        interaction_events = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_interaction_events.name,
                "--mode",
                "interaction",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if interaction_events.returncode == 0:
        fail("physical-device interaction receipts must reject succeeded receipts without an approved interaction event")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_interaction_command:
        modified = json.loads(json.dumps(physical_interaction_receipt))
        modified["commands"] = [
            command
            for command in modified["commands"]
            if command.get("class") != "ios-physical-interaction"
        ]
        json.dump(modified, bad_interaction_command)
        bad_interaction_command.flush()
        interaction_command = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_interaction_command.name,
                "--mode",
                "interaction",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if interaction_command.returncode == 0:
        fail("physical-device interaction receipts must reject succeeded receipts without an interaction command")
```

- [ ] **Step 3: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because receipt mode `interaction` is not supported yet.

- [ ] **Step 4: Update receipt validator mode handling**

In `validate_ios_physical_device_receipt_data()` in `scripts/aak.py`, update the mode guard:

```python
    if receipt_mode and receipt_mode not in {"readiness", "smoke", "interaction"}:
        errors.append("mode must be readiness, smoke, or interaction")
```

Add the interaction policy immediately after the existing smoke policy:

```python
    if receipt_mode == "interaction":
        if target.get("wdaAttempted"):
            errors.append("target.wdaAttempted must be false for interaction receipts until WDA evidence policy exists")
        if result == "succeeded":
            for key in ("installAttempted", "launchAttempted"):
                if not target.get(key):
                    errors.append(f"target.{key} must be true for succeeded interaction receipts")
```

After `validate_receipt_commands(commands, errors)`, add:

```python
    if receipt_mode in {"smoke", "interaction"} and result == "succeeded" and isinstance(commands, list):
        for index, command in enumerate(commands):
            if not isinstance(command, dict):
                continue
            if command.get("result") != "succeeded":
                errors.append(f"commands[{index}].result must be succeeded when receipt result is succeeded")
            if command.get("exitCode") != 0:
                errors.append(f"commands[{index}].exitCode must be 0 when receipt result is succeeded")
    if receipt_mode == "interaction" and result == "succeeded" and isinstance(commands, list):
        if not any(isinstance(command, dict) and command.get("class") == "ios-physical-interaction" for command in commands):
            errors.append("commands must include an ios-physical-interaction command when interaction result is succeeded")
```

In the expected-event checks, add:

```python
    if receipt_mode == "interaction" and result == "succeeded" and isinstance(expected_events, list):
        for event in ("approved-app-installed", "approved-app-launched", "approved-app-interacted"):
            if event not in expected_events:
                errors.append(f"evidence.expectedEvents must include {event} for succeeded interaction receipts")
```

The existing smoke event check should remain in place. If it is currently hard-coded for smoke only, leave it as smoke-specific and add this interaction block separately.

- [ ] **Step 5: Update JSON Schema mode and conditional policy**

In `schemas/ios-physical-device.receipt.schema.json`, update:

```json
"mode": { "enum": ["readiness", "smoke", "interaction"] }
```

Add a new `allOf` conditional after the smoke conditional:

```json
{
  "if": {
    "required": ["mode", "result"],
    "properties": {
      "mode": { "const": "interaction" },
      "result": { "const": "succeeded" }
    }
  },
  "then": {
    "properties": {
      "target": {
        "required": ["installAttempted", "launchAttempted", "wdaAttempted"],
        "properties": {
          "installAttempted": { "const": true },
          "launchAttempted": { "const": true },
          "wdaAttempted": { "const": false }
        }
      },
      "commands": {
        "items": {
          "required": ["result", "exitCode"],
          "properties": {
            "result": { "const": "succeeded" },
            "exitCode": { "const": 0 }
          }
        },
        "contains": {
          "type": "object",
          "required": ["class"],
          "properties": {
            "class": { "const": "ios-physical-interaction" }
          }
        }
      },
      "evidence": {
        "properties": {
          "expectedEvents": {
            "allOf": [
              { "contains": { "const": "approved-app-installed" } },
              { "contains": { "const": "approved-app-launched" } },
              { "contains": { "const": "approved-app-interacted" } }
            ]
          }
        }
      },
      "privacy": {
        "properties": {
          "screenshots": { "const": "none" },
          "rawAccessibilityTrees": { "const": false }
        }
      }
    }
  }
}
```

- [ ] **Step 6: Run focused receipt checks**

Run:

```bash
python3 scripts/aak.py validate-ios-physical-device-receipt templates/ios-physical-device-interaction.receipt.example.json --adapter templates/adapter.example.json --mode interaction --approval-ref example-approval-001 --json
python3 scripts/validate-release.py
```

Expected: both pass.

- [ ] **Step 7: Commit**

```bash
git add scripts/aak.py scripts/validate-release.py schemas/ios-physical-device.receipt.schema.json templates/ios-physical-device-interaction.receipt.example.json
git commit -m "feat: validate iOS physical interaction receipts"
```

### Task 3: Render Workflow Interaction Mode

**Files:**
- Modify: `templates/github-actions/ios-physical-device.yml`
- Modify: `scripts/validate-release.py`

- [ ] **Step 1: Add failing render validation**

In `scripts/validate-release.py`, inside the rendered `ios_physical_workflow_text` assertions, add:

```python
        if "options: [readiness, smoke, interaction]" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must expose interaction dispatch mode")
```

- [ ] **Step 2: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because the workflow input options only include readiness and smoke.

- [ ] **Step 3: Update workflow template**

In `templates/github-actions/ios-physical-device.yml`, update the `mode` input options:

```yaml
        options: [readiness, smoke, interaction]
```

- [ ] **Step 4: Render and inspect**

Run:

```bash
rm -rf /tmp/aak-physical-interaction-render
python3 scripts/aak.py render-workflows --adapter templates/adapter.example.json --output /tmp/aak-physical-interaction-render --force
rg -n "options: \\[readiness, smoke, interaction\\]|interaction" /tmp/aak-physical-interaction-render/ios-physical-device.yml
python3 scripts/validate-release.py
```

Expected: rendered workflow exposes interaction mode; release validation passes.

- [ ] **Step 5: Commit**

```bash
git add templates/github-actions/ios-physical-device.yml scripts/validate-release.py
git commit -m "ci: expose iOS physical interaction mode"
```

### Task 4: Document Interaction Promotion

**Files:**
- Modify: `docs/adopting-ios-physical-device.md`
- Modify: `docs/adapter-contract.md`
- Modify: `scripts/validate-release.py`

- [ ] **Step 1: Add documentation coverage checks**

In `scripts/validate-release.py`, in the documentation assertions section, add checks that both docs mention interaction:

```python
    adopting_physical = (ROOT / "docs" / "adopting-ios-physical-device.md").read_text(encoding="utf-8")
    adapter_contract = (ROOT / "docs" / "adapter-contract.md").read_text(encoding="utf-8")
    if "interactionCommand" not in adopting_physical or "approved-app-interacted" not in adopting_physical:
        fail("iOS physical-device adoption docs must document interaction promotion")
    if "physicalDevice.interactionCommand" not in adapter_contract:
        fail("adapter contract docs must document physicalDevice.interactionCommand")
```

If `adopting_physical` and `adapter_contract` are already loaded in this function, reuse the existing variables instead of duplicating them.

- [ ] **Step 2: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because docs do not mention interaction promotion yet.

- [ ] **Step 3: Update adapter contract docs**

In `docs/adapter-contract.md`, under **iOS Physical Device Fields**, add:

```markdown
- `physicalDevice.interactionCommand` is the private command for the next rung after install/launch smoke. It may prove a small approved interaction marker, such as a foreground process observation, private health event, or private log marker, but public receipts must still omit WDA/Appium sessions, screenshots, raw accessibility trees, raw device inventories, raw logs, device identifiers, account content, and local paths.
```

Update the validation command paragraph:

```markdown
Run the same guard with `--mode interaction` before promoting to interaction smoke:

```bash
python3 scripts/aak.py validate-ios-physical-device-adapter \
  --adapter .apple-agent-kit.json \
  --mode interaction \
  --json
```
```

- [ ] **Step 4: Update adoption docs**

In `docs/adopting-ios-physical-device.md`, after **Smoke Promotion**, add:

```markdown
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
```

- [ ] **Step 5: Run validation**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add docs/adopting-ios-physical-device.md docs/adapter-contract.md scripts/validate-release.py
git commit -m "docs: explain iOS physical interaction promotion"
```

### Task 5: Public Closeout and Merge

**Files:**
- Use generated diff only.

- [ ] **Step 1: Run full local validation**

Run:

```bash
python3 scripts/validate-release.py
git diff --check
```

Expected: both pass.

- [ ] **Step 2: Run closeout review**

Run:

```bash
skills/codex-pr-closeout-review/scripts/codex-pr-review --mode local --parallel-tests "python3 scripts/validate-release.py"
```

Expected: clean, no actionable findings.

- [ ] **Step 3: Push and open PR**

Run:

```bash
git status --short
git push -u origin HEAD
gh pr create --fill --base main
```

Expected: PR opens against `main`.

- [ ] **Step 4: Merge when green**

Run:

```bash
gh pr checks --watch
gh pr view --json state,mergeable,mergeStateStatus,statusCheckRollup,url
```

If checks are green and the PR is mergeable, merge using the repository's normal strategy:

```bash
gh pr merge --squash --delete-branch
git switch main
git pull --ff-only
```

Expected: public Apple Agent Kit `main` contains the interaction mode contract.

### Task 6: Private Downstream Interaction Dogfood

**Files:**
- Modify only the private downstream app repo.
- Do not commit private identifiers, raw logs, screenshots, device inventories, runner labels, signing teams, bundle identifiers, account data, private URLs, or raw receipts to Apple Agent Kit.

- [ ] **Step 1: Create a private downstream branch**

Run in the private iOS app repo:

```bash
git switch main
git pull --ff-only
git switch -c codex/aak-ios-physical-interaction
```

Expected: branch is based on the latest private `main`.

- [ ] **Step 2: Update the private adapter**

Set the public Apple Agent Kit merge commit from Task 5 in an environment variable, then edit `.apple-agent-kit.json` in the private repo:

```bash
PUBLIC_AAK_INTERACTION_MERGE_COMMIT_SHA="$(git -C /path/to/apple-agent-kit rev-parse main)"
test "${#PUBLIC_AAK_INTERACTION_MERGE_COMMIT_SHA}" -eq 40
```

Make these JSON changes:

```json
{
  "ci": {
    "appleAgentKitRef": "value from PUBLIC_AAK_INTERACTION_MERGE_COMMIT_SHA"
  },
  "physicalDevice": {
    "interactionCommand": "scripts/aak-ios-physical-interaction.sh"
  }
}
```

Expected: `ci.appleAgentKitRef` points to the merged public AAK commit and `physicalDevice.interactionCommand` points to the new private script.

- [ ] **Step 3: Add the private interaction script**

Create `scripts/aak-ios-physical-interaction.sh` in the private repo. Start from the existing private smoke script and make these exact behavior changes:

```bash
#!/usr/bin/env bash
set -euo pipefail

# The script must:
# 1. Require AAK_PHYSICAL_RECEIPT_PATH, AAK_PHYSICAL_DEVICE_ALIAS,
#    AAK_PHYSICAL_DEVICE_NAME, AAK_PHYSICAL_BUNDLE_ID,
#    AAK_PHYSICAL_APPROVAL_REF, and AAK_PHYSICAL_MODE.
# 2. Exit 64 unless AAK_PHYSICAL_MODE is interaction.
# 3. Run the same approved preflight as smoke.
# 4. Install and launch the same approved preview app.
# 5. Run one private interaction probe that does not use WDA/Appium,
#    screenshots, raw accessibility trees, or raw device inventory publication.
# 6. Write only a sanitized log artifact and an ios-physical-device/v1
#    receipt with mode interaction.
```

The private interaction probe should be one deterministic, privacy-safe check that the app reached an approved post-launch marker. Use the first available option in this order:

```text
1. A private app health command already present in the repo.
2. A private sanitized log marker probe that writes raw output only to a temp file and deletes it.
3. A private process/launch-state observation that emits only a boolean success in the sanitized log.
```

The receipt must include:

```json
{
  "result": "succeeded",
  "mode": "interaction",
  "target": {
    "installAttempted": true,
    "launchAttempted": true,
    "wdaAttempted": false
  },
  "commands": [
    {
      "id": "physical-interaction-preflight",
      "class": "ios-physical-readiness",
      "exitCode": 0,
      "result": "succeeded"
    },
    {
      "id": "physical-interaction-install-launch",
      "class": "ios-physical-smoke",
      "exitCode": 0,
      "result": "succeeded"
    },
    {
      "id": "physical-interaction-marker",
      "class": "ios-physical-interaction",
      "exitCode": 0,
      "result": "succeeded"
    }
  ],
  "evidence": {
    "expectedEvents": [
      "xcode-available",
      "devicectl-available",
      "approved-device-resolved",
      "device-unlocked",
      "automation-mode-ready",
      "approved-app-installed",
      "approved-app-launched",
      "approved-app-interacted"
    ],
    "observedEventCount": 8
  },
  "privacy": {
    "screenshots": "none",
    "rawAccessibilityTrees": false,
    "redactSecrets": true
  }
}
```

Expected: the script is executable and writes only a sanitized receipt plus sanitized log on both success and failure.

- [ ] **Step 4: Render the workflow**

Run in the private repo:

```bash
rm -rf /tmp/private-aak-interaction-render
python3 /path/to/apple-agent-kit/scripts/aak.py render-workflows \
  --adapter .apple-agent-kit.json \
  --output /tmp/private-aak-interaction-render \
  --force
cp /tmp/private-aak-interaction-render/ios-physical-device.yml .github/workflows/ios-physical-device.yml
```

Expected: `.github/workflows/ios-physical-device.yml` includes `options: [readiness, smoke, interaction]` and checks out the merged public AAK commit.

- [ ] **Step 5: Validate private changes locally**

Run in the private repo:

```bash
python3 /path/to/apple-agent-kit/scripts/aak.py validate-adapter .apple-agent-kit.json --json
python3 /path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-adapter --adapter .apple-agent-kit.json --mode interaction --json
python3 /path/to/apple-agent-kit/scripts/aak.py prepare-ios-physical-device --adapter .apple-agent-kit.json --script /tmp/aak-ios-physical-interaction.sh --approval ios-physical-device --approval-ref opaque-interaction-local-check --mode interaction --json
bash -n scripts/aak-ios-physical-interaction.sh
git diff --check -- .apple-agent-kit.json .github/workflows/ios-physical-device.yml scripts/aak-ios-physical-interaction.sh
```

Expected: all pass.

- [ ] **Step 6: Commit, PR, and merge private branch**

Run in the private repo:

```bash
git add .apple-agent-kit.json .github/workflows/ios-physical-device.yml scripts/aak-ios-physical-interaction.sh
git commit -m "ci: add AAK iOS physical interaction lane"
git push -u origin HEAD
gh pr create --fill --base main
gh pr checks --watch
```

If checks are green and the PR is mergeable, merge through the normal private repo path.

Expected: private `main` contains the rendered interaction workflow and adapter.

- [ ] **Step 7: Refresh private adapter secret and dispatch interaction**

After merge, run in the private repo:

```bash
git switch main
git pull --ff-only
PRIVATE_REPO="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
RUN_DATE="$(date -u +%Y%m%d)"
gh secret set APPLE_AGENT_KIT_ADAPTER_JSON --repo "$PRIVATE_REPO" < .apple-agent-kit.json
gh workflow run ios-physical-device.yml \
  --repo "$(gh repo view --json nameWithOwner --jq .nameWithOwner)" \
  --ref main \
  -f approval=ios-physical-device \
  -f approval_ref="opaque-interaction-${RUN_DATE}-gha" \
  -f mode=interaction
```

Expected: the workflow passes adapter validation, prepares the interaction command, runs the command, validates the interaction receipt, and uploads only allowlisted sanitized artifacts.

- [ ] **Step 8: Validate downloaded receipt locally**

Download the artifacts for the interaction run and run:

```bash
python3 /path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  /path/to/downloaded/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode interaction \
  --approval-ref "opaque-interaction-${RUN_DATE}-gha" \
  --json
```

Expected: validator returns `"ok": true`, `"result": "succeeded"`, and `"physical_device_actions": true`.

### Task 7: Public Proof Record After Dogfood

**Files:**
- Create: `docs/proof-records/ios-physical-interaction-private-preview-${RUN_DATE}.md`
- Modify: `docs/proof-records/index.md`

- [ ] **Step 1: Create sanitized proof record**

After the private interaction run passes, generate the proof record from the downloaded sanitized receipt. Run this from Apple Agent Kit, with the receipt path and public AAK commit set explicitly:

```bash
export AAK_INTERACTION_RECEIPT=/path/to/downloaded/ios-physical-device.receipt.json
export PUBLIC_AAK_INTERACTION_MERGE_COMMIT_SHA="$(git rev-parse main)"
export RUN_DATE="$(date -u +%F)"
python3 <<'PY'
import json
import os
from pathlib import Path

receipt_path = Path(os.environ["AAK_INTERACTION_RECEIPT"])
receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
run_date = os.environ["RUN_DATE"]
commit = os.environ["PUBLIC_AAK_INTERACTION_MERGE_COMMIT_SHA"]
artifact = (receipt.get("evidence", {}).get("artifacts") or [{}])[0]
withheld = receipt.get("evidence", {}).get("withheld") or []
commands = receipt.get("commands") or []
interaction_command = next((command for command in commands if command.get("class") == "ios-physical-interaction"), {})
target = receipt.get("target", {})
preflight = receipt.get("preflight", {})
privacy = receipt.get("privacy", {})

proof = f"""# iOS Physical-Device Interaction Proof - {run_date}

This record captures a sanitized proof that the Apple Agent Kit iOS physical-device lane can promote from install-and-launch smoke to a minimal approved interaction marker in a private iOS preview app repository.

## Public Pieces

- Public kit repository: `neonwatty/apple-agent-kit`
- Apple Agent Kit commit used by the private adapter: `{commit}`
- Downstream repo class: private iOS preview app repository
- Receipt schema: `{receipt.get("schemaVersion")}`
- Receipt kind: `{receipt.get("kind")}`
- Command mode: `{receipt.get("mode")}`
- Run date: `{run_date}`

## Interaction Proof Run

- Trigger: default-branch private workflow dispatch
- Result: {receipt.get("result")}
- Mode: {receipt.get("mode")}
- Observed event count: {receipt.get("evidence", {}).get("observedEventCount")}
- Sanitized artifact count: {len(receipt.get("evidence", {}).get("artifacts") or [])}
- Sanitized log size: {artifact.get("sizeBytes")} bytes
- Sanitized log SHA-256: `{artifact.get("sha256")}`
- Withheld evidence count: {len(withheld)}
- Withheld evidence classes:
"""
for item in withheld:
    proof += f"  - {item.get('label')}\n"
proof += f"""
The validated receipt reported:

- `xcodeAvailable`: {str(preflight.get("xcodeAvailable")).lower()}
- `devicectlAvailable`: {str(preflight.get("devicectlAvailable")).lower()}
- `deviceResolved`: {str(preflight.get("deviceResolved")).lower()}
- `deviceLocked`: {str(preflight.get("deviceLocked")).lower()}
- `automationModeReady`: {str(preflight.get("automationModeReady")).lower()}
- `physicalDeviceActions`: {str(target.get("physicalDeviceActions")).lower()}
- `installAttempted`: {str(target.get("installAttempted")).lower()}
- `launchAttempted`: {str(target.get("launchAttempted")).lower()}
- `wdaAttempted`: {str(target.get("wdaAttempted")).lower()}
- `screenshots`: `{privacy.get("screenshots")}`
- `rawAccessibilityTrees`: {str(privacy.get("rawAccessibilityTrees")).lower()}
- interaction command result: `{interaction_command.get("result")}`

## Privacy Boundary

This proof record intentionally omits private repo names, private URLs, device names, runner labels, bundle identifiers, local paths, raw logs, screenshots, account content, raw accessibility trees, raw device inventories, and raw receipt JSON.
"""

output = Path("docs/proof-records") / f"ios-physical-interaction-private-preview-{run_date}.md"
output.write_text(proof, encoding="utf-8")
print(output)
PY
```

Expected: the generated proof contains only sanitized receipt facts, counts, hashes, and withheld evidence labels.

- [ ] **Step 2: Index the proof**

Add one entry to `docs/proof-records/index.md`:

Use the same `RUN_DATE` value from Step 1 and add:

```bash
printf '%s\n' "- [iOS Physical-Device Interaction Proof - ${RUN_DATE}](ios-physical-interaction-private-preview-${RUN_DATE}.md)"
```

- [ ] **Step 3: Validate and close out**

Run:

```bash
python3 scripts/validate-release.py
git diff --check
skills/codex-pr-closeout-review/scripts/codex-pr-review --mode local --parallel-tests "python3 scripts/validate-release.py"
```

Expected: all pass.

- [ ] **Step 4: Commit and merge proof PR**

Run:

```bash
git add "docs/proof-records/ios-physical-interaction-private-preview-${RUN_DATE}.md" docs/proof-records/index.md
git commit -m "docs: add iOS physical interaction proof"
git push -u origin HEAD
gh pr create --fill --base main
```

Merge when clean and mergeable.

## Self-Review Notes

- Spec coverage: The plan covers public adapter command support, CLI mode plumbing, workflow dispatch options, receipt schema and validator policy, public sterile fixture, docs, release validation, private downstream dogfood, and sanitized proof record.
- Token scan: The public implementation tasks contain exact field names, command names, event names, file paths, and validation commands. Future run-specific values are handled through shell variables and a receipt-driven proof generator instead of inline fill-in tokens.
- Type consistency: The new mode is consistently named `interaction`; the adapter field is `physicalDevice.interactionCommand`; the required interaction receipt command class is `ios-physical-interaction`; the required event is `approved-app-interacted`.
