# iOS Physical Device Smoke Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the iOS physical-device lane fail clearly on stale/private adapter contracts, then promote the proven readiness path to a privacy-safe smoke contract.

**Architecture:** Keep Apple Agent Kit public and reusable: contract checks live in `scripts/aak.py`, reusable GitHub Actions behavior lives in `templates/github-actions/ios-physical-device.yml`, and release validation remains the main proof harness. Private app/device details stay outside this repository; only sanitized proof summaries may be committed.

**Tech Stack:** Python 3 standard library, GitHub Actions YAML templates, JSON adapter/receipt contracts, `scripts/validate-release.py`.

---

## File Structure

- Modify `scripts/aak.py`: add an explicit `validate-ios-physical-device-adapter` command and tighten smoke receipt policy.
- Modify `templates/github-actions/ios-physical-device.yml`: validate the physical-device adapter contract before command preparation.
- Modify `scripts/validate-release.py`: add negative and positive validation coverage for stale adapter secrets and smoke receipts.
- Modify `templates/ios-physical-device.receipt.example.json`: keep the readiness example intact unless the smoke task adds a separate example.
- Create `templates/ios-physical-device-smoke.receipt.example.json`: public, sterile smoke receipt fixture.
- Modify `scripts/validate-release.py` required-file list if a new smoke receipt fixture is added.
- Modify `docs/adopting-ios-physical-device.md`: document the clearer adapter guard and smoke promotion rules.
- Modify `docs/adapter-contract.md`: document the explicit physical-device adapter validation command.
- Do not commit private downstream app adapter values, runner labels, device names, screenshots, logs, or raw receipts.

### Task 1: Add Explicit Physical-Device Adapter Validation

**Files:**
- Modify: `scripts/aak.py`
- Modify: `scripts/validate-release.py`

- [ ] **Step 1: Add a failing release validation for stale physical-device adapter secrets**

Add this block in `scripts/validate-release.py` after the existing readiness `prepare-ios-physical-device` positive check:

```python
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as stale_physical_adapter:
        stale_adapter = load_json("templates/adapter.example.json")
        stale_adapter.pop("physicalDevice", None)
        json.dump(stale_adapter, stale_physical_adapter)
        stale_physical_adapter.flush()
        stale_contract = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                stale_physical_adapter.name,
                "--mode",
                "readiness",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if stale_contract.returncode == 0:
        fail("physical-device adapter validation must reject adapters without physicalDevice")
    if "iOS physical-device adapter contract failed" not in stale_contract.stderr:
        fail("physical-device adapter validation must explain stale or incomplete adapter contracts")
```

- [ ] **Step 2: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because `validate-ios-physical-device-adapter` is not implemented yet.

- [ ] **Step 3: Add the CLI command implementation**

In `scripts/aak.py`, add this function near `command_prepare_ios_physical_device`:

```python
def command_validate_ios_physical_device_adapter(args: argparse.Namespace) -> int:
    adapter, errors = load_and_validate_adapter(Path(args.adapter).expanduser().resolve())
    plan: dict[str, Any] | None = None
    if adapter is not None:
        plan, plan_errors = build_ios_physical_device_plan(adapter, mode=args.mode)
        errors.extend(plan_errors)
    if errors:
        message = "iOS physical-device adapter contract failed; refresh the private adapter secret or checked-in adapter before dispatching this lane"
        if args.json:
            emit_json({"ok": False, "message": message, "errors": errors})
        else:
            eprint(f"error: {message}")
            for error in errors:
                eprint(f"error: {error}")
        return 1
    assert plan is not None
    payload = {
        "ok": True,
        "mode": args.mode,
        "deviceAlias": plan.get("deviceAlias"),
        "commandField": plan.get("commandField"),
        "receiptPathConfigured": bool(plan.get("receiptPath")),
        "artifactCount": len(plan.get("artifactPaths") or []),
    }
    if args.json:
        emit_json(payload)
    else:
        print(f"valid iOS physical-device adapter: {plan.get('deviceAlias')}")
    return 0
```

- [ ] **Step 4: Register the parser**

In `build_parser()` in `scripts/aak.py`, before `prepare-ios-physical-device`, add:

```python
    physical_validate_parser = subparsers.add_parser(
        "validate-ios-physical-device-adapter",
        help="Validate that an adapter can dispatch an approved iOS physical-device lane.",
    )
    physical_validate_parser.add_argument("--adapter", required=True, help="Adapter JSON path.")
    physical_validate_parser.add_argument("--mode", choices=["readiness", "smoke"], default="readiness", help="Physical-device mode to validate.")
    physical_validate_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    physical_validate_parser.set_defaults(func=command_validate_ios_physical_device_adapter)
```

- [ ] **Step 5: Run focused checks**

Run:

```bash
python3 scripts/aak.py validate-ios-physical-device-adapter --adapter templates/adapter.example.json --mode readiness --json
python3 scripts/aak.py validate-ios-physical-device-adapter --adapter templates/adapter.example.json --mode smoke --json
python3 scripts/validate-release.py
```

Expected: both direct commands return `ok: true`; release validation passes.

- [ ] **Step 6: Commit**

```bash
git add scripts/aak.py scripts/validate-release.py
git commit -m "feat: validate iOS physical-device adapter contracts"
```

### Task 2: Add Workflow Guard Before Prepare

**Files:**
- Modify: `templates/github-actions/ios-physical-device.yml`
- Modify: `scripts/validate-release.py`

- [ ] **Step 1: Add failing template validation**

In the `ios_physical_workflow_text` assertions inside `scripts/validate-release.py`, add:

```python
        guard_index = ios_physical_workflow_text.find("Validate iOS physical-device adapter")
        prepare_index = ios_physical_workflow_text.find("Prepare iOS physical-device command")
        if guard_index < 0 or prepare_index < 0 or guard_index > prepare_index:
            fail("iOS physical-device workflow must validate the physical-device adapter contract before prepare")
        if "validate-ios-physical-device-adapter" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must use the explicit physical-device adapter validator")
```

- [ ] **Step 2: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because the workflow template has no explicit physical-device adapter validation step.

- [ ] **Step 3: Update the workflow template**

In `templates/github-actions/ios-physical-device.yml`, insert this step immediately after `Validate private adapter` and before `Prepare iOS physical-device command`:

```yaml
      - name: Validate iOS physical-device adapter
        env:
          AAK_DISPATCH_MODE: ${{ github.event.inputs.mode }}
        run: |
          set -euo pipefail
          python3 .aak/apple-agent-kit/scripts/aak.py validate-ios-physical-device-adapter \
            --adapter .apple-agent-kit.json \
            --mode "$AAK_DISPATCH_MODE" \
            --json
```

- [ ] **Step 4: Run release validation**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: PASS.

- [ ] **Step 5: Render workflows and inspect the generated guard**

Run:

```bash
rm -rf /tmp/aak-ios-physical-guard-render
python3 scripts/aak.py render-workflows --adapter templates/adapter.example.json --output /tmp/aak-ios-physical-guard-render --force
rg -n "Validate iOS physical-device adapter|validate-ios-physical-device-adapter|Prepare iOS physical-device command" /tmp/aak-ios-physical-guard-render/ios-physical-device.yml
```

Expected: the validation step appears before prepare.

- [ ] **Step 6: Commit**

```bash
git add templates/github-actions/ios-physical-device.yml scripts/validate-release.py
git commit -m "ci: guard iOS physical-device workflow adapter contract"
```

### Task 3: Tighten Public Smoke Receipt Policy

**Files:**
- Modify: `scripts/aak.py`
- Create: `templates/ios-physical-device-smoke.receipt.example.json`
- Modify: `scripts/validate-release.py`

- [ ] **Step 1: Create a public sterile smoke receipt fixture**

Create `templates/ios-physical-device-smoke.receipt.example.json`:

```json
{
  "schemaVersion": "ios-physical-device/v1",
  "kind": "ios-physical-device.receipt",
  "adapter": {
    "name": "example-preview",
    "platform": "ios"
  },
  "startedAt": "2026-07-05T00:00:00Z",
  "completedAt": "2026-07-05T00:02:00Z",
  "result": "succeeded",
  "mode": "smoke",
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
      "id": "physical-smoke",
      "class": "ios-physical-smoke",
      "summary": "Installed and launched the approved preview app on the approved preview device with sanitized evidence only",
      "durationSeconds": 30,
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
      "app-installed",
      "app-launched"
    ],
    "observedEventCount": 6,
    "artifacts": [
      {
        "label": "sanitized-physical-smoke-log",
        "path": "artifacts/ios-physical-device/smoke.log",
        "sha256": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
        "sizeBytes": 768
      }
    ],
    "withheld": [
      {
        "label": "raw-device-inventory",
        "reason": "device inventories can include private identifiers"
      },
      {
        "label": "raw-install-log",
        "reason": "install logs can include private device, host, and app metadata"
      },
      {
        "label": "screenshots",
        "reason": "the public smoke contract does not require screenshots"
      }
    ]
  },
  "privacy": {
    "screenshots": "none",
    "rawAccessibilityTrees": false,
    "redactSecrets": true,
    "assertions": [
      "No UDID, serial number, device name, hostname, or local path was published.",
      "No screenshot, raw accessibility tree, account content, or private device inventory was published.",
      "Only sanitized hash-backed evidence was retained."
    ]
  },
  "strongestAttemptedDisproof": "Checked explicit approval, approved device alias resolution, install and launch success, absence of WDA, absence of screenshots, and sanitized evidence boundaries."
}
```

- [ ] **Step 2: Add failing smoke validation cases**

In `scripts/validate-release.py`, after the readiness receipt checks, add:

```python
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-physical-device-receipt",
        "templates/ios-physical-device-smoke.receipt.example.json",
        "--adapter",
        "templates/adapter.example.json",
        "--mode",
        "smoke",
        "--approval-ref",
        "example-approval-001",
        "--json",
    ])
    smoke_receipt = load_json("templates/ios-physical-device-smoke.receipt.example.json")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_smoke_wda:
        modified = json.loads(json.dumps(smoke_receipt))
        modified["target"]["wdaAttempted"] = True
        json.dump(modified, bad_smoke_wda)
        bad_smoke_wda.flush()
        smoke_wda = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_smoke_wda.name,
                "--mode",
                "smoke",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if smoke_wda.returncode == 0:
        fail("physical-device smoke receipts must reject WDA attempts until WDA evidence policy exists")
```

- [ ] **Step 3: Run validation and verify the new negative case fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because smoke receipts currently allow `wdaAttempted`.

- [ ] **Step 4: Tighten smoke receipt validation**

In `validate_ios_physical_device_receipt_data()` in `scripts/aak.py`, immediately after the readiness-only block, add:

```python
    if receipt_mode == "smoke":
        if target.get("wdaAttempted"):
            errors.append("target.wdaAttempted must be false for smoke receipts until WDA evidence policy exists")
        if screenshots_policy != "none":
            errors.append("privacy.screenshots must be none for smoke receipts until sterile screenshot policy is promoted")
```

- [ ] **Step 5: Add the new fixture to required files**

In `scripts/validate-release.py`, add this path to `REQUIRED_FILES`:

```python
    "templates/ios-physical-device-smoke.receipt.example.json",
```

- [ ] **Step 6: Run release validation**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add scripts/aak.py scripts/validate-release.py templates/ios-physical-device-smoke.receipt.example.json
git commit -m "feat: define sterile iOS physical-device smoke receipts"
```

### Task 4: Document Promotion Rules

**Files:**
- Modify: `docs/adopting-ios-physical-device.md`
- Modify: `docs/adapter-contract.md`

- [ ] **Step 1: Update adoption docs**

Add this section to `docs/adopting-ios-physical-device.md` after the existing readiness dispatch instructions:

```markdown
## Adapter Contract Guard

The rendered workflow validates the generic adapter first, then validates the iOS physical-device contract with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-adapter \
  --adapter .apple-agent-kit.json \
  --mode readiness \
  --json
```

If this fails in GitHub Actions after a successful local run, refresh the private `APPLE_AGENT_KIT_ADAPTER_JSON` secret from the current private adapter. The failure means the workflow is using stale or incomplete private adapter JSON, not that device automation has started.

## Smoke Promotion

`readiness` proves Xcode, `devicectl`, approved device resolution, unlocked state, and Automation Mode without installing or launching the app.

`smoke` is the next rung. It may install and launch the approved preview app on the approved preview device, but the public reusable contract still rejects WDA/Appium attempts, screenshots, raw accessibility trees, raw device inventories, device identifiers, host identifiers, account content, and private local paths.

Use a separate opaque approval reference for every smoke dispatch. Validate smoke receipts with:

```bash
python3 path/to/apple-agent-kit/scripts/aak.py validate-ios-physical-device-receipt \
  artifacts/ios-physical-device/ios-physical-device.receipt.json \
  --adapter .apple-agent-kit.json \
  --mode smoke \
  --approval-ref opaque-smoke-approval-001 \
  --verify-artifacts \
  --json
```
```

- [ ] **Step 2: Update adapter contract docs**

Add this bullet list under the physical-device adapter section in `docs/adapter-contract.md`:

```markdown
Before dispatching a manual physical-device workflow, validate the physical-device-specific adapter contract:

```bash
python3 scripts/aak.py validate-ios-physical-device-adapter \
  --adapter .apple-agent-kit.json \
  --mode readiness \
  --json
```

Use `--mode smoke` before promoting to install/launch smoke. This check is intentionally separate from `validate-adapter`: a generic adapter may be structurally valid while still missing the private physical-device fields required for a gated device lane.
```

- [ ] **Step 3: Run docs/release validation**

Run:

```bash
python3 scripts/validate-release.py
git diff --check
```

Expected: both pass.

- [ ] **Step 4: Commit**

```bash
git add docs/adopting-ios-physical-device.md docs/adapter-contract.md
git commit -m "docs: explain iOS physical-device smoke promotion"
```

### Task 5: Dogfood In A Private iOS App Repo

**Files:**
- Do not modify public Apple Agent Kit files in this task.
- Modify only the private downstream app repo.
- Do not commit private identifiers, raw logs, screenshots, device inventories, runner labels, signing teams, bundle identifiers, or account data to Apple Agent Kit.

- [ ] **Step 1: Publish the Apple Agent Kit branch**

Run in this repository:

```bash
python3 scripts/validate-release.py
git status --short
git log --oneline -4
```

Expected: validation passes; only planned commits are present.

- [ ] **Step 2: Open and merge the Apple Agent Kit PR after CI**

Run in this repository:

```bash
git push -u origin HEAD
gh pr create --fill --base main
gh pr checks --watch
```

Expected: CI is green and the PR can be merged. After merge, record the public Apple Agent Kit commit SHA for the private downstream adapter.

- [ ] **Step 3: Update the private downstream adapter**

Run in a private downstream iOS app worktree, with the root supplied by the operator outside this repository:

```bash
cd "$PRIVATE_IOS_APP_ROOT"
git checkout -b codex/aak-ios-physical-smoke
test -n "$PUBLIC_AAK_COMMIT_SHA"
python3 - <<'PY'
import json
import os
from pathlib import Path

path = Path(".apple-agent-kit.json")
adapter = json.loads(path.read_text(encoding="utf-8"))
adapter["ci"]["appleAgentKitRef"] = os.environ["PUBLIC_AAK_COMMIT_SHA"]
physical = adapter.setdefault("physicalDevice", {})
physical["smokeCommand"] = "scripts/aak-ios-physical-smoke.sh"
physical["allowedEvidence"] = ["hashes"]
physical["allowedArtifactGlobs"] = [
    "artifacts/aak-ios-physical-device/ios-physical-device.receipt.json",
    "artifacts/aak-ios-physical-device/*.log"
]
path.write_text(json.dumps(adapter, indent=2) + "\n", encoding="utf-8")
PY
```

Expected: the adapter gains `smokeCommand` and points to the merged public Apple Agent Kit commit.

- [ ] **Step 4: Add a private smoke command**

Create `scripts/aak-ios-physical-smoke.sh` in the private downstream app repo. It must:

```text
1. Resolve only the approved private device binding from AAK-provided environment.
2. Verify Xcode and devicectl availability.
3. Verify the approved device is present, unlocked, and Automation Mode ready.
4. Build the approved preview app if the private repo does not already provide a build artifact.
5. Install the approved preview app.
6. Launch the approved preview app.
7. Write a sanitized `ios-physical-device/v1` receipt with mode `smoke`.
8. Hash sanitized logs through AAK artifact helpers or equivalent SHA-256 calculation.
9. Withhold raw device inventory, raw install logs, raw launch logs, screenshots, accessibility trees, device identifiers, host identifiers, account content, and local paths.
```

Expected: the script is executable and emits the same receipt shape as `templates/ios-physical-device-smoke.receipt.example.json`.

- [ ] **Step 5: Validate private adapter and smoke script locally**

Run in the private downstream app repo:

```bash
python3 "$PUBLIC_AAK_ROOT/scripts/aak.py" validate-ios-physical-device-adapter \
  --adapter .apple-agent-kit.json \
  --mode smoke \
  --json
bash -n scripts/aak-ios-physical-smoke.sh
```

Expected: adapter validation succeeds and shell syntax is valid.

- [ ] **Step 6: Dispatch private smoke workflow after merge**

After the downstream branch merges, refresh the private `APPLE_AGENT_KIT_ADAPTER_JSON` Actions secret from the current private adapter, then run:

```bash
gh workflow run ios-physical-device.yml \
  --ref main \
  -f approval=ios-physical-device \
  -f approval_ref=opaque-smoke-approval-001 \
  -f mode=smoke
```

Expected: the workflow passes adapter validation, prepares the smoke command, runs install/launch smoke, validates the receipt, and uploads only allowlisted sanitized artifacts.

- [ ] **Step 7: Record a sanitized public proof summary**

If the smoke run passes, create a new Apple Agent Kit proof record containing only:

```text
- run date
- public Apple Agent Kit commit SHA
- downstream repo class, not private identifiers
- receipt schema and mode
- result
- installAttempted true
- launchAttempted true
- wdaAttempted false
- screenshots none
- rawAccessibilityTrees false
- observed event count
- sanitized artifact count and SHA-256 hashes
- withheld evidence count/classes
```

Expected: no private bundle identifiers, device names, UDIDs, serials, runner labels, local paths, screenshots, account content, raw logs, or private URLs.

### Task 6: Closeout Review

**Files:**
- Use repository closeout skill and generated diff only.

- [ ] **Step 1: Run full validation**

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

Expected: no blocking findings.

- [ ] **Step 3: Verify privacy boundary**

Run:

```bash
rg -n "UDID|serial|runner|bundleIdentifier|iphone|iPhone|/Users|DerivedData|APPLE_AGENT_KIT_ADAPTER_JSON" docs templates scripts schemas README.md
```

Expected: only generic public examples or documentation-safe mentions appear; no private downstream identifiers or raw evidence are present.

- [ ] **Step 4: Prepare PR summary**

Use this summary:

```markdown
## Summary
- add explicit validation for iOS physical-device adapter contracts before workflow prepare
- define a sterile install/launch smoke receipt policy while keeping WDA, screenshots, raw accessibility, and raw device evidence out of scope
- document readiness-to-smoke promotion and stale private adapter secret recovery

## Validation
- python3 scripts/validate-release.py
- git diff --check
- skills/codex-pr-closeout-review/scripts/codex-pr-review --mode local --parallel-tests "python3 scripts/validate-release.py"
```
