# iOS Device Lab Health Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a reusable, privacy-safe iOS device-lab health gate that proves the physical-device lane is alive before running deeper app-specific physical-device rungs.

**Architecture:** Keep the gate as a small sibling to the existing iOS physical-device workflow: AAK validates adapter policy, prepares a private command, validates a sterile lab-health receipt, renders an optional GitHub Actions workflow, and documents the evidence boundary. Private repos own the real `devicectl`, Xcode, Automation Mode, lock-state, and optional WDA-cleanup probe; Apple Agent Kit only defines the public contract and sanitized proof surface.

**Tech Stack:** Python 3 standard library, JSON Schema, GitHub Actions workflow templates, sanitized JSON receipt fixtures, `scripts/validate-release.py`.

---

## File Structure

- Modify `scripts/aak.py`: add lab-health adapter planning, receipt validation, prepare/validate CLI commands, parser registration, workflow rendering support, and sanitized summaries.
- Create `schemas/ios-device-lab-health.receipt.schema.json`: schema for the sterile lab-health receipt.
- Create `templates/ios-device-lab-health.receipt.example.json`: passing public receipt fixture with no private identifiers.
- Create `templates/github-actions/ios-device-lab-health.yml`: optional reusable workflow for checking device-lab health before deeper rungs.
- Modify `templates/adapter.example.json`: add generic `physicalDevice.labHealthCommand` and `physicalDevice.labHealthReceiptPath`.
- Modify `scripts/validate-release.py`: required-file registration plus positive/negative checks for adapter validation, prepare output, receipt validation, schema parity, workflow rendering, and docs.
- Modify `docs/adopting-ios-physical-device.md`: document when to run lab health and how it differs from app rungs.
- Modify `docs/adapter-contract.md`: document `labHealthCommand`, `labHealthReceiptPath`, and the receipt contract.
- Modify `docs/proof-records/index.md` and create one sanitized proof record only after private dogfood succeeds.
- Do not commit private adapter values, runner labels, real device names, hardware identifiers, host identifiers, screenshots, raw logs, accessibility trees, WDA sessions, account content, local paths, or app-specific product smoke profiles.

### Task 1: Add Lab-Health Adapter Contract

**Files:**
- Modify: `scripts/validate-release.py`
- Modify: `scripts/aak.py`
- Modify: `templates/adapter.example.json`

- [ ] **Step 1: Write failing release checks for adapter planning**

In `scripts/validate-release.py`, add the schema/template paths to `REQUIRED_FILES`:

```python
    "schemas/ios-device-lab-health.receipt.schema.json",
    "templates/ios-device-lab-health.receipt.example.json",
    "templates/github-actions/ios-device-lab-health.yml",
```

Inside `check_cli()`, after the existing `validate-ios-physical-device-adapter --mode matrix` coverage, add:

```python
    with tempfile.TemporaryDirectory(prefix="aak-lab-health-prepare-") as lab_output:
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-device-lab-health",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(lab_output) / "ios-device-lab-health.sh"),
            "--approval",
            "ios-device-lab-health",
            "--approval-ref",
            "example-approval-001",
            "--json",
        ])
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-device-lab-health-adapter",
        "--adapter",
        "templates/adapter.example.json",
        "--json",
    ])
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_lab_command_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"].pop("labHealthCommand", None)
        json.dump(modified, missing_lab_command_adapter)
        missing_lab_command_adapter.flush()
        missing_lab_command = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-adapter",
                "--adapter",
                missing_lab_command_adapter.name,
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_lab_command.returncode == 0:
        fail("iOS device-lab health adapter validation must require physicalDevice.labHealthCommand")
```

- [ ] **Step 2: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because the schema/template/workflow files and lab-health commands do not exist yet.

- [ ] **Step 3: Extend adapter validation keys**

In `scripts/aak.py`, update the `physicalDevice` allowed-key set in `validate_adapter_data()` to include:

```python
                "labHealthCommand",
                "labHealthReceiptPath",
```

Update the non-empty string validation tuple for `physicalDevice` fields to include:

```python
                "labHealthCommand",
                "labHealthReceiptPath",
```

- [ ] **Step 4: Add the lab-health plan builder**

In `scripts/aak.py`, near `build_ios_physical_device_plan()`, add:

```python
def build_ios_device_lab_health_plan(adapter: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    platforms = require_object(adapter, "platforms", errors, "adapter")
    ios_config = platforms.get("ios") if isinstance(platforms.get("ios"), dict) else {}
    if not ios_config:
        errors.append("adapter.platforms.ios must be configured for device-lab health")
        ios_config = {}

    physical = require_object(adapter, "physicalDevice", errors, "adapter")
    privacy = require_object(adapter, "privacy", errors, "adapter")

    device_alias = physical.get("deviceAlias") or "preview-iphone"
    if not isinstance(device_alias, str) or not device_alias:
        errors.append("adapter.physicalDevice.deviceAlias must be a non-empty string when present")
        device_alias = ""
    elif not SAFE_ID_RE.fullmatch(device_alias):
        errors.append("adapter.physicalDevice.deviceAlias must be a sanitized identifier")

    require_string(ios_config, "physicalDeviceName", errors, "adapter.platforms.ios")
    command = require_string(physical, "labHealthCommand", errors, "adapter.physicalDevice")

    raw_ax = require_bool(privacy, "rawAccessibilityTrees", errors, "adapter.privacy")
    redact = require_bool(privacy, "redactSecrets", errors, "adapter.privacy")
    screenshots = require_string(privacy, "screenshots", errors, "adapter.privacy")
    if raw_ax:
        errors.append("adapter.privacy.rawAccessibilityTrees must be false")
    if not redact:
        errors.append("adapter.privacy.redactSecrets must be true")
    if screenshots and screenshots not in {"none", "sterile-only"}:
        errors.append("adapter.privacy.screenshots must be none or sterile-only")

    receipt_path = physical.get("labHealthReceiptPath") or "artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json"
    if not isinstance(receipt_path, str) or not receipt_path:
        errors.append("adapter.physicalDevice.labHealthReceiptPath must be a non-empty string when present")
        receipt_path = ""
    elif receipt_path:
        reject_unsafe_relative_path(receipt_path, "adapter.physicalDevice.labHealthReceiptPath", errors)

    return (
        {
            "platform": "ios",
            "command": command,
            "commandField": "labHealthCommand",
            "deviceAlias": device_alias,
            "receiptPath": receipt_path,
            "artifactPaths": [receipt_path] if receipt_path else [],
            "physical_device_actions": True,
        },
        errors,
    )
```

- [ ] **Step 5: Add adapter validation and prepare commands**

In `scripts/aak.py`, near `command_validate_ios_physical_device_adapter()`, add:

```python
def command_validate_ios_device_lab_health_adapter(args: argparse.Namespace) -> int:
    message = (
        "iOS device-lab health adapter contract failed; refresh the private adapter secret "
        "or checked-in adapter before dispatching this lane"
    )
    adapter_path = Path(args.adapter).expanduser().resolve()
    adapter, errors = load_and_validate_adapter(adapter_path)
    plan: dict[str, Any] | None = None
    if adapter is not None:
        plan, plan_errors = build_ios_device_lab_health_plan(adapter)
        errors.extend(plan_errors)
    if errors:
        if args.json:
            emit_json({"ok": False, "message": message, "errors": sanitize_adapter_file_errors(errors)})
        else:
            eprint(f"error: {message}")
            for error in sanitize_adapter_file_errors(errors):
                eprint(f"error: {error}")
        return 1
    assert plan is not None
    payload = {
        "ok": True,
        "deviceAlias": plan.get("deviceAlias"),
        "commandField": plan.get("commandField"),
        "receiptPathConfigured": bool(plan.get("receiptPath")),
        "artifactCount": len(plan.get("artifactPaths") or []),
    }
    if args.json:
        emit_json(payload)
    else:
        print(f"valid iOS device-lab health adapter: {plan.get('deviceAlias')}")
    return 0
```

Add:

```python
def command_prepare_ios_device_lab_health(args: argparse.Namespace) -> int:
    if args.approval != "ios-device-lab-health":
        message = "approval must exactly equal ios-device-lab-health"
        if args.json:
            emit_json({"ok": False, "errors": [message]})
        else:
            eprint(f"error: {message}")
        return 1
    if not args.approval_ref or not SAFE_ID_RE.fullmatch(args.approval_ref):
        message = "--approval-ref must be a sanitized identifier"
        if args.json:
            emit_json({"ok": False, "errors": [message]})
        else:
            eprint(f"error: {message}")
        return 1

    adapter_path = Path(args.adapter).expanduser().resolve()
    adapter, errors = load_and_validate_adapter(adapter_path)
    plan: dict[str, Any] = {}
    if adapter is not None:
        plan, plan_errors = build_ios_device_lab_health_plan(adapter)
        errors.extend(plan_errors)
    if errors:
        if args.json:
            emit_json({"ok": False, "path": str(adapter_path), "errors": sanitize_adapter_file_errors(errors)})
        else:
            for error in sanitize_adapter_file_errors(errors):
                eprint(f"error: {error}")
        return 1

    script_path = Path(args.script).expanduser().resolve()
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_lines = [
        "#!/bin/bash",
        "set -euo pipefail",
        f"export AAK_LAB_HEALTH_DEVICE_ALIAS={shlex.quote(str(plan['deviceAlias']))}",
        f"export AAK_LAB_HEALTH_RECEIPT_PATH={shlex.quote(str(plan['receiptPath']))}",
        f"export AAK_LAB_HEALTH_APPROVAL_REF={shlex.quote(args.approval_ref)}",
        str(plan["command"]),
        "",
    ]
    script_path.write_text("\n".join(script_lines), encoding="utf-8")
    script_path.chmod(0o700)
    if args.github_output:
        write_physical_github_output(Path(args.github_output).expanduser().resolve(), plan)

    if args.json:
        emit_json({
            "ok": True,
            "path": str(adapter_path),
            "plan": {
                "artifactCount": len(plan.get("artifactPaths") or []),
                "commandField": plan.get("commandField"),
                "deviceAlias": plan.get("deviceAlias"),
                "physical_device_actions": True,
                "receiptPathConfigured": bool(plan.get("receiptPath")),
            },
        })
    else:
        print(f"prepared iOS device-lab health command: {script_path}")
    return 0
```

- [ ] **Step 6: Register parsers**

In `build_parser()` in `scripts/aak.py`, add:

```python
    lab_validate_parser = subparsers.add_parser(
        "validate-ios-device-lab-health-adapter",
        help="Validate that an adapter can dispatch the iOS device-lab health lane.",
    )
    lab_validate_parser.add_argument("--adapter", required=True, help="Adapter JSON path.")
    lab_validate_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    lab_validate_parser.set_defaults(func=command_validate_ios_device_lab_health_adapter)

    lab_prepare_parser = subparsers.add_parser(
        "prepare-ios-device-lab-health",
        help="Prepare a private iOS device-lab health command from an adapter.",
    )
    lab_prepare_parser.add_argument("--adapter", required=True, help="Adapter JSON path.")
    lab_prepare_parser.add_argument("--script", required=True, help="Output script path.")
    lab_prepare_parser.add_argument("--approval", required=True, help="Must equal ios-device-lab-health.")
    lab_prepare_parser.add_argument("--approval-ref", required=True, help="Sanitized private approval reference.")
    lab_prepare_parser.add_argument("--github-output", help="Optional GitHub output file.")
    lab_prepare_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    lab_prepare_parser.set_defaults(func=command_prepare_ios_device_lab_health)
```

- [ ] **Step 7: Update the example adapter**

In `templates/adapter.example.json`, inside `physicalDevice`, add:

```json
    "labHealthCommand": "make ios-device-lab-health",
    "labHealthReceiptPath": "artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json",
```

- [ ] **Step 8: Run focused checks**

Run:

```bash
python3 scripts/aak.py validate-ios-device-lab-health-adapter --adapter templates/adapter.example.json --json
tmpdir="$(mktemp -d)"
python3 scripts/aak.py prepare-ios-device-lab-health --adapter templates/adapter.example.json --script "$tmpdir/ios-device-lab-health.sh" --approval ios-device-lab-health --approval-ref example-approval-001 --json
```

Expected: both return `ok: true`; the generated script exports only sanitized AAK variables.

- [ ] **Step 9: Commit**

```bash
git add scripts/aak.py scripts/validate-release.py templates/adapter.example.json
git commit -m "feat: add iOS device lab health adapter contract"
```

### Task 2: Add Lab-Health Receipt Validation

**Files:**
- Modify: `scripts/validate-release.py`
- Modify: `scripts/aak.py`
- Create: `schemas/ios-device-lab-health.receipt.schema.json`
- Create: `templates/ios-device-lab-health.receipt.example.json`

- [ ] **Step 1: Write failing release checks for the receipt**

In `scripts/validate-release.py`, after lab-health prepare validation, add:

```python
    lab_health_schema = load_json("schemas/ios-device-lab-health.receipt.schema.json")
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-device-lab-health-receipt",
        "templates/ios-device-lab-health.receipt.example.json",
        "--adapter",
        "templates/adapter.example.json",
        "--approval-ref",
        "example-approval-001",
        "--json",
    ])
    lab_health_receipt = load_json("templates/ios-device-lab-health.receipt.example.json")
    if lab_health_receipt.get("schemaVersion") != "ios-device-lab-health/v1":
        fail("iOS device-lab health receipt fixture must use ios-device-lab-health/v1")
    if not isinstance(lab_health_schema.get("properties", {}).get("lab", {}), dict):
        fail("iOS device-lab health schema must define lab checks")
```

Add negative checks:

```python
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_lab_health:
        modified = json.loads(json.dumps(lab_health_receipt))
        modified["lab"]["deviceLocked"] = True
        json.dump(modified, bad_lab_health)
        bad_lab_health.flush()
        bad_lab_health_result = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                bad_lab_health.name,
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if bad_lab_health_result.returncode == 0:
        fail("iOS device-lab health receipts must reject succeeded locked-device state")
```

- [ ] **Step 2: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because the receipt validator and files do not exist.

- [ ] **Step 3: Add receipt data validator**

In `scripts/aak.py`, near `validate_ios_physical_device_receipt_data()`, add:

```python
def validate_ios_device_lab_health_receipt_data(receipt: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    collect_forbidden_contract_values(receipt, errors)
    reject_unknown_keys(
        receipt,
        {
            "schemaVersion",
            "kind",
            "adapter",
            "startedAt",
            "completedAt",
            "result",
            "approval",
            "target",
            "lab",
            "commands",
            "evidence",
            "privacy",
            "strongestAttemptedDisproof",
        },
        errors,
        "root",
    )
    if receipt.get("schemaVersion") != "ios-device-lab-health/v1":
        errors.append("schemaVersion must be ios-device-lab-health/v1")
    if receipt.get("kind") != "ios-device-lab-health.receipt":
        errors.append("kind must be ios-device-lab-health.receipt")

    adapter = require_object(receipt, "adapter", errors, "root")
    reject_unknown_keys(adapter, {"name", "platform"}, errors, "adapter")
    platform_name = require_string(adapter, "platform", errors, "adapter")
    if platform_name and platform_name != "ios":
        errors.append("adapter.platform must be ios")

    require_datetime_string(receipt, "startedAt", errors, "root")
    require_datetime_string(receipt, "completedAt", errors, "root")
    result = require_string(receipt, "result", errors, "root")
    if result and result not in {"succeeded", "failed", "canceled", "skipped", "timed-out"}:
        errors.append("result has an unsupported value")

    approval = require_object(receipt, "approval", errors, "root")
    reject_unknown_keys(approval, {"mode", "approvalRef"}, errors, "approval")
    approval_mode = require_string(approval, "mode", errors, "approval")
    approval_ref = require_string(approval, "approvalRef", errors, "approval")
    if approval_mode and approval_mode != "explicit-private-approval":
        errors.append("approval.mode must be explicit-private-approval")
    if approval_ref and not SAFE_ID_RE.fullmatch(approval_ref):
        errors.append("approval.approvalRef must be a sanitized identifier")

    target = require_object(receipt, "target", errors, "root")
    reject_unknown_keys(target, {"deviceAlias", "physicalDeviceActions", "appInstalled", "appLaunched", "wdaCleanupAttempted"}, errors, "target")
    require_string(target, "deviceAlias", errors, "target")
    if target.get("physicalDeviceActions") is not True:
        errors.append("target.physicalDeviceActions must be true")
    for key in ("appInstalled", "appLaunched"):
        if target.get(key) not in {False, None}:
            errors.append(f"target.{key} must be false or omitted for lab-health receipts")

    lab = require_object(receipt, "lab", errors, "root")
    reject_unknown_keys(
        lab,
        {
            "xcodeAvailable",
            "devicectlAvailable",
            "deviceResolved",
            "deviceLocked",
            "automationModeReady",
            "wdaProcessClean",
        },
        errors,
        "lab",
    )
    for key in ("xcodeAvailable", "devicectlAvailable", "deviceResolved", "deviceLocked", "automationModeReady"):
        require_bool(lab, key, errors, "lab")
    if lab.get("wdaProcessClean") is not None:
        require_bool(lab, "wdaProcessClean", errors, "lab")
    if result == "succeeded":
        for key in ("xcodeAvailable", "devicectlAvailable", "deviceResolved", "automationModeReady"):
            if lab.get(key) is not True:
                errors.append(f"lab.{key} must be true when result is succeeded")
        if lab.get("deviceLocked") is not False:
            errors.append("lab.deviceLocked must be false when result is succeeded")

    commands = receipt.get("commands")
    validate_receipt_commands(commands, errors)
    if result == "succeeded" and isinstance(commands, list):
        if not any(isinstance(command, dict) and command.get("class") == "ios-device-lab-health" for command in commands):
            errors.append("commands must include an ios-device-lab-health command when result is succeeded")

    evidence = require_object(receipt, "evidence", errors, "root")
    validate_evidence_block(evidence, errors, screenshots_policy="none", result=result)
    if result == "succeeded":
        expected_events = evidence.get("expectedEvents")
        if isinstance(expected_events, list):
            for event_name in ("xcode-available", "devicectl-available", "approved-device-resolved", "device-unlocked", "automation-mode-ready"):
                if event_name not in expected_events:
                    errors.append(f"evidence.expectedEvents must include {event_name} for succeeded lab-health receipts")
        withheld = evidence.get("withheld")
        if isinstance(withheld, list):
            for label in ("raw-device-inventory", "raw-preflight-log"):
                if not any(isinstance(item, dict) and item.get("label") == label for item in withheld):
                    errors.append(f"evidence.withheld must include {label} for lab-health receipts")

    privacy = require_object(receipt, "privacy", errors, "root")
    validate_privacy_block(privacy, errors)
    if privacy.get("screenshots") != "none":
        errors.append("privacy.screenshots must be none for lab-health receipts")
    disproof = require_string(receipt, "strongestAttemptedDisproof", errors, "root")
    if disproof and len(disproof) > 500:
        errors.append("strongestAttemptedDisproof must be 500 characters or fewer")
    return errors
```

- [ ] **Step 4: Add receipt path command**

In `scripts/aak.py`, add:

```python
def command_validate_ios_device_lab_health_receipt_path(
    path: Path,
    *,
    json_output: bool = False,
    adapter_path: Path | None = None,
    expected_approval_ref: str | None = None,
) -> int:
    receipt, errors = load_json_file(path)
    adapter_plan: dict[str, Any] | None = None
    if adapter_path is not None:
        adapter, adapter_errors = load_and_validate_adapter(adapter_path.expanduser().resolve())
        errors.extend(adapter_errors)
        if adapter is not None:
            adapter_plan, plan_errors = build_ios_device_lab_health_plan(adapter)
            errors.extend(plan_errors)
    if receipt is not None:
        errors.extend(validate_ios_device_lab_health_receipt_data(receipt))
        approval = receipt.get("approval") if isinstance(receipt.get("approval"), dict) else {}
        if expected_approval_ref is not None and approval.get("approvalRef") != expected_approval_ref:
            errors.append("approval.approvalRef must match the workflow dispatch approval_ref")
        if adapter_plan is not None:
            target = receipt.get("target") if isinstance(receipt.get("target"), dict) else {}
            if target.get("deviceAlias") != adapter_plan.get("deviceAlias"):
                errors.append("target.deviceAlias must match adapter.physicalDevice.deviceAlias")
    if errors:
        if json_output:
            emit_json({"ok": False, "path": str(path), "errors": errors})
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1
    assert receipt is not None
    if json_output:
        emit_json({
            "ok": True,
            "path": str(path),
            "result": receipt.get("result"),
            "deviceAlias": (receipt.get("target") or {}).get("deviceAlias"),
            "physical_device_actions": bool((receipt.get("target") or {}).get("physicalDeviceActions")),
        })
    else:
        print(f"valid iOS device-lab health receipt: {(receipt.get('target') or {}).get('deviceAlias')}")
    return 0
```

Register parser:

```python
    lab_receipt_parser = subparsers.add_parser(
        "validate-ios-device-lab-health-receipt",
        help="Validate an iOS device-lab health receipt.",
    )
    lab_receipt_parser.add_argument("path", help="Receipt JSON path.")
    lab_receipt_parser.add_argument("--adapter", help="Adapter JSON path.")
    lab_receipt_parser.add_argument("--approval-ref", help="Expected sanitized approval reference.")
    lab_receipt_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    lab_receipt_parser.set_defaults(
        func=lambda args: command_validate_ios_device_lab_health_receipt_path(
            Path(args.path),
            json_output=args.json,
            adapter_path=Path(args.adapter) if args.adapter else None,
            expected_approval_ref=args.approval_ref,
        )
    )
```

- [ ] **Step 5: Create schema**

Create `schemas/ios-device-lab-health.receipt.schema.json`:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://example.invalid/apple-agent-kit/ios-device-lab-health.receipt.schema.json",
  "title": "Apple Agent Kit iOS Device Lab Health Receipt",
  "type": "object",
  "additionalProperties": false,
  "required": ["schemaVersion", "kind", "adapter", "startedAt", "completedAt", "result", "approval", "target", "lab", "commands", "evidence", "privacy", "strongestAttemptedDisproof"],
  "properties": {
    "schemaVersion": { "const": "ios-device-lab-health/v1" },
    "kind": { "const": "ios-device-lab-health.receipt" },
    "adapter": {
      "type": "object",
      "additionalProperties": false,
      "required": ["name", "platform"],
      "properties": {
        "name": { "type": "string", "minLength": 1 },
        "platform": { "const": "ios" }
      }
    },
    "startedAt": { "type": "string", "format": "date-time" },
    "completedAt": { "type": "string", "format": "date-time" },
    "result": { "enum": ["succeeded", "failed", "canceled", "skipped", "timed-out"] },
    "approval": {
      "type": "object",
      "additionalProperties": false,
      "required": ["mode", "approvalRef"],
      "properties": {
        "mode": { "const": "explicit-private-approval" },
        "approvalRef": { "type": "string", "pattern": "^[A-Za-z0-9._:-]{1,128}$" }
      }
    },
    "target": {
      "type": "object",
      "additionalProperties": false,
      "required": ["deviceAlias", "physicalDeviceActions", "appInstalled", "appLaunched", "wdaCleanupAttempted"],
      "properties": {
        "deviceAlias": { "type": "string", "pattern": "^[A-Za-z0-9._:-]{1,128}$" },
        "physicalDeviceActions": { "const": true },
        "appInstalled": { "const": false },
        "appLaunched": { "const": false },
        "wdaCleanupAttempted": { "type": "boolean" }
      }
    },
    "lab": {
      "type": "object",
      "additionalProperties": false,
      "required": ["xcodeAvailable", "devicectlAvailable", "deviceResolved", "deviceLocked", "automationModeReady", "wdaProcessClean"],
      "properties": {
        "xcodeAvailable": { "type": "boolean" },
        "devicectlAvailable": { "type": "boolean" },
        "deviceResolved": { "type": "boolean" },
        "deviceLocked": { "type": "boolean" },
        "automationModeReady": { "type": "boolean" },
        "wdaProcessClean": { "type": "boolean" }
      }
    },
    "commands": { "$ref": "#/$defs/commands" },
    "evidence": { "$ref": "#/$defs/evidence" },
    "privacy": { "$ref": "#/$defs/privacy" },
    "strongestAttemptedDisproof": { "type": "string", "minLength": 1, "maxLength": 500 }
  },
  "allOf": [
    {
      "if": {
        "properties": { "result": { "const": "succeeded" } },
        "required": ["result"]
      },
      "then": {
        "properties": {
          "lab": {
            "type": "object",
            "required": ["xcodeAvailable", "devicectlAvailable", "deviceResolved", "deviceLocked", "automationModeReady"],
            "properties": {
              "xcodeAvailable": { "const": true },
              "devicectlAvailable": { "const": true },
              "deviceResolved": { "const": true },
              "deviceLocked": { "const": false },
              "automationModeReady": { "const": true }
            }
          },
          "commands": {
            "type": "array",
            "allOf": [
              {
                "contains": {
                  "type": "object",
                  "required": ["class"],
                  "properties": { "class": { "const": "ios-device-lab-health" } }
                }
              }
            ]
          }
        }
      }
    }
  ],
  "$defs": {
    "commands": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["id", "class", "summary", "durationSeconds", "exitCode", "result"],
        "properties": {
          "id": { "type": "string", "pattern": "^[A-Za-z0-9._:-]{1,128}$" },
          "class": { "type": "string", "pattern": "^[A-Za-z0-9._:-]{1,128}$" },
          "summary": { "type": "string", "minLength": 1, "maxLength": 240 },
          "durationSeconds": { "type": "number", "minimum": 0 },
          "exitCode": { "type": "integer" },
          "result": { "enum": ["succeeded", "failed", "canceled", "skipped", "timed-out"] }
        }
      }
    },
    "evidence": {
      "type": "object",
      "additionalProperties": false,
      "required": ["expectedEvents", "observedEventCount", "artifacts", "withheld"],
      "properties": {
        "expectedEvents": { "type": "array", "minItems": 1, "items": { "type": "string", "minLength": 1 } },
        "observedEventCount": { "type": "integer", "minimum": 0 },
        "artifacts": { "type": "array" },
        "withheld": { "type": "array" }
      }
    },
    "privacy": {
      "type": "object",
      "additionalProperties": false,
      "required": ["screenshots", "rawAccessibilityTrees", "redactSecrets", "assertions"],
      "properties": {
        "screenshots": { "const": "none" },
        "rawAccessibilityTrees": { "const": false },
        "redactSecrets": { "const": true },
        "assertions": { "type": "array", "minItems": 1, "items": { "type": "string", "minLength": 1 } }
      }
    }
  }
}
```

- [ ] **Step 6: Create example receipt**

Create `templates/ios-device-lab-health.receipt.example.json`:

```json
{
  "schemaVersion": "ios-device-lab-health/v1",
  "kind": "ios-device-lab-health.receipt",
  "adapter": {
    "name": "example-preview",
    "platform": "ios"
  },
  "startedAt": "2026-07-08T00:00:00Z",
  "completedAt": "2026-07-08T00:01:00Z",
  "result": "succeeded",
  "approval": {
    "mode": "explicit-private-approval",
    "approvalRef": "example-approval-001"
  },
  "target": {
    "deviceAlias": "preview-iphone",
    "physicalDeviceActions": true,
    "appInstalled": false,
    "appLaunched": false,
    "wdaCleanupAttempted": true
  },
  "lab": {
    "xcodeAvailable": true,
    "devicectlAvailable": true,
    "deviceResolved": true,
    "deviceLocked": false,
    "automationModeReady": true,
    "wdaProcessClean": true
  },
  "commands": [
    {
      "id": "lab-health-preflight",
      "class": "ios-device-lab-health",
      "summary": "Checked approved iOS device-lab readiness without app launch",
      "durationSeconds": 5,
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
      "wda-process-clean"
    ],
    "observedEventCount": 6,
    "artifacts": [],
    "withheld": [
      {
        "label": "raw-device-inventory",
        "reason": "device inventories can include private identifiers"
      },
      {
        "label": "raw-preflight-log",
        "reason": "raw preflight output can include device names, host paths, signing identities, and private identifiers"
      },
      {
        "label": "raw-wda-process-list",
        "reason": "raw process listings can include private bundle identifiers and host details"
      }
    ]
  },
  "privacy": {
    "screenshots": "none",
    "rawAccessibilityTrees": false,
    "redactSecrets": true,
    "assertions": [
      "No app install or launch was attempted by the lab-health gate.",
      "No screenshot, raw accessibility tree, raw device inventory, raw process list, or local path is uploaded.",
      "The receipt uses only sanitized aliases and boolean readiness states."
    ]
  },
  "strongestAttemptedDisproof": "Checked Xcode, devicectl, approved alias resolution, unlock state, Automation Mode readiness, optional WDA process cleanup, no app install or launch, no screenshot capture, and withheld raw inventories/logs."
}
```

- [ ] **Step 7: Run focused receipt checks**

Run:

```bash
python3 -m json.tool schemas/ios-device-lab-health.receipt.schema.json >/dev/null
python3 -m json.tool templates/ios-device-lab-health.receipt.example.json >/dev/null
python3 scripts/aak.py validate-ios-device-lab-health-receipt templates/ios-device-lab-health.receipt.example.json --adapter templates/adapter.example.json --approval-ref example-approval-001 --json
python3 scripts/validate-release.py
```

Expected: all pass.

- [ ] **Step 8: Commit**

```bash
git add scripts/aak.py scripts/validate-release.py schemas/ios-device-lab-health.receipt.schema.json templates/ios-device-lab-health.receipt.example.json
git commit -m "feat: validate iOS device lab health receipts"
```

### Task 3: Add Reusable Workflow Template

**Files:**
- Create: `templates/github-actions/ios-device-lab-health.yml`
- Modify: `scripts/aak.py`
- Modify: `scripts/validate-release.py`

- [ ] **Step 1: Write failing workflow release checks**

In `scripts/validate-release.py`, inside the workflow render validation block, add:

```python
        lab_health_workflow = Path(output) / "ios-device-lab-health.yml"
        if not lab_health_workflow.is_file():
            fail("render-workflows must render the iOS device-lab health workflow")
        lab_health_workflow_text = lab_health_workflow.read_text(encoding="utf-8")
        for required_text in (
            "validate-ios-device-lab-health-adapter",
            "prepare-ios-device-lab-health",
            "validate-ios-device-lab-health-receipt",
            "ios-device-lab-health",
        ):
            if required_text not in lab_health_workflow_text:
                fail(f"iOS device-lab health workflow must include {required_text}")
        if "ref: 0123456789abcdef0123456789abcdef01234567" not in lab_health_workflow_text:
            fail("iOS device-lab health workflow must pin Apple Agent Kit checkout when adapter ref is pinned")
```

- [ ] **Step 2: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL because the workflow template has not been created.

- [ ] **Step 3: Create workflow template**

Create `templates/github-actions/ios-device-lab-health.yml`:

```yaml
name: Apple Agent Kit iOS Device Lab Health

on:
  workflow_dispatch:
    inputs:
      approval:
        description: Type ios-device-lab-health to run the gated device-lab health lane
        required: true
        type: string
      approval_ref:
        description: Private approval reference for this device-lab health run
        required: true
        type: string

permissions:
  contents: read

concurrency:
  group: ios-device-lab-health-${{ github.ref }}
  cancel-in-progress: false

jobs:
  lab-health:
    name: iOS device lab health
    runs-on: [self-hosted, macOS, ios-physical]
    timeout-minutes: 15
    steps:
      - name: Check out repository
        uses: actions/checkout@v6

      - name: Checkout Apple Agent Kit
        uses: actions/checkout@v6
        with:
          repository: neonwatty/apple-agent-kit
          ref: 0000000000000000000000000000000000000000
          path: .aak/apple-agent-kit

      - name: Materialize private adapter
        env:
          APPLE_AGENT_KIT_ADAPTER_JSON: ${{ secrets.APPLE_AGENT_KIT_ADAPTER_JSON }}
        run: |
          set -euo pipefail
          test -n "$APPLE_AGENT_KIT_ADAPTER_JSON"
          printf '%s' "$APPLE_AGENT_KIT_ADAPTER_JSON" > .apple-agent-kit.json

      - name: Validate private adapter
        run: python3 .aak/apple-agent-kit/scripts/aak.py validate-adapter .apple-agent-kit.json --json

      - name: Validate iOS device-lab health adapter
        run: |
          set -euo pipefail
          python3 .aak/apple-agent-kit/scripts/aak.py validate-ios-device-lab-health-adapter \
            --adapter .apple-agent-kit.json \
            --json

      - name: Prepare iOS device-lab health command
        id: lab-health
        env:
          AAK_DISPATCH_APPROVAL: ${{ github.event.inputs.approval }}
          AAK_DISPATCH_APPROVAL_REF: ${{ github.event.inputs.approval_ref }}
        run: |
          set -euo pipefail
          python3 .aak/apple-agent-kit/scripts/aak.py prepare-ios-device-lab-health \
            --adapter .apple-agent-kit.json \
            --script .aak/ios-device-lab-health-command.sh \
            --github-output "$GITHUB_OUTPUT" \
            --approval "$AAK_DISPATCH_APPROVAL" \
            --approval-ref "$AAK_DISPATCH_APPROVAL_REF"

      - name: Reset iOS device-lab health receipt
        run: |
          set -euo pipefail
          python3 <<'PY'
          import os
          from pathlib import Path

          receipt = os.environ.get("AAK_LAB_HEALTH_RECEIPT_PATH", "")
          if receipt:
              Path(receipt).unlink(missing_ok=True)
          PY
        env:
          AAK_LAB_HEALTH_RECEIPT_PATH: ${{ steps.lab-health.outputs.receipt_path }}

      - name: Xcode readiness
        run: python3 .aak/apple-agent-kit/scripts/aak.py check-xcode --json

      - name: Run iOS device-lab health command
        # AAK_PRIVATE_ENV
        run: bash .aak/ios-device-lab-health-command.sh

      - name: Validate iOS device-lab health receipt
        id: validate-lab-health-receipt
        if: ${{ always() && steps.lab-health.outputs.receipt_path != '' }}
        env:
          AAK_DISPATCH_APPROVAL_REF: ${{ github.event.inputs.approval_ref }}
        run: |
          set -euo pipefail
          python3 .aak/apple-agent-kit/scripts/aak.py validate-ios-device-lab-health-receipt \
            "${{ steps.lab-health.outputs.receipt_path }}" \
            --adapter .apple-agent-kit.json \
            --approval-ref "$AAK_DISPATCH_APPROVAL_REF" \
            --json

      - name: Device-lab boundary assertion
        if: ${{ always() && steps.validate-lab-health-receipt.outcome == 'success' }}
        run: |
          set -euo pipefail
          echo "Device-lab health was explicitly approved; raw device inventories, hardware identifiers, host identifiers, screenshots, raw accessibility trees, WDA sessions, logs, local paths, and private account content must stay out of uploaded evidence."

      - name: Upload iOS device-lab health receipt
        if: ${{ always() && steps.lab-health.outputs.receipt_path != '' && steps.validate-lab-health-receipt.outcome == 'success' }}
        uses: actions/upload-artifact@v7
        with:
          name: ios-device-lab-health-receipt
          path: ${{ steps.lab-health.outputs.receipt_path }}
          if-no-files-found: warn
          retention-days: 14
```

- [ ] **Step 4: Add private env rendering for lab health**

In `render_text()` in `scripts/aak.py`, add an `if template_name == "ios-device-lab-health.yml"` block mirroring `ios-physical-device.yml`:

```python
    if template_name == "ios-device-lab-health.yml":
        label_text = "[" + ", ".join(physical_labels) + "]"
        text = re.sub(r"runs-on: \[[^\n]+\]", f"runs-on: {label_text}", text)
        if SHA_RE.fullmatch(apple_agent_kit_ref):
            text = text.replace("ref: 0000000000000000000000000000000000000000", f"ref: {apple_agent_kit_ref}")
        plan, plan_errors = build_ios_device_lab_health_plan(adapter)
        if not plan_errors:
            private_env = ((adapter.get("physicalDevice") or {}).get("privateEnv") or {}) if isinstance(adapter.get("physicalDevice"), dict) else {}
            text = text.replace("        # AAK_PRIVATE_ENV\n", render_github_env_block(private_env))
        else:
            text = text.replace("        # AAK_PRIVATE_ENV\n", "")
```

- [ ] **Step 5: Run workflow render checks**

Run:

```bash
rm -rf /tmp/aak-lab-health-render
python3 scripts/aak.py render-workflows --adapter templates/adapter.example.json --output /tmp/aak-lab-health-render --force
rg -n "validate-ios-device-lab-health-adapter|prepare-ios-device-lab-health|validate-ios-device-lab-health-receipt|ref: 0123456789abcdef0123456789abcdef01234567" /tmp/aak-lab-health-render/ios-device-lab-health.yml
python3 scripts/validate-release.py
```

Expected: render contains all required commands and pinned ref; release validation passes.

- [ ] **Step 6: Commit**

```bash
git add templates/github-actions/ios-device-lab-health.yml scripts/aak.py scripts/validate-release.py
git commit -m "ci: add iOS device lab health workflow"
```

### Task 4: Documentation And Public Proof Record

**Files:**
- Modify: `docs/adopting-ios-physical-device.md`
- Modify: `docs/adapter-contract.md`
- Modify: `docs/proof-records/index.md`
- Create after dogfood: `docs/proof-records/ios-device-lab-health-private-preview-2026-07-08.md`
- Modify: `scripts/validate-release.py`

- [ ] **Step 1: Add release doc assertions**

In `scripts/validate-release.py`, near existing documentation assertions, add:

```python
    if "labHealthCommand" not in adopting_physical or "ios-device-lab-health" not in adopting_physical:
        fail("iOS physical-device adoption docs must document device-lab health")
    if "physicalDevice.labHealthCommand" not in adapter_contract or "ios-device-lab-health/v1" not in adapter_contract:
        fail("adapter contract docs must document iOS device-lab health")
```

- [ ] **Step 2: Run validation and verify it fails**

Run:

```bash
python3 scripts/validate-release.py
```

Expected: FAIL until docs are updated.

- [ ] **Step 3: Update adopting docs**

In `docs/adopting-ios-physical-device.md`, add a section before the device-test ladder section:

```markdown
## Device-Lab Health Gate

Run the iOS device-lab health gate before deeper physical-device rungs when you need to prove the shared device lane is alive. It checks the reusable lab conditions, not app behavior: Xcode availability, `devicectl` availability, approved alias resolution, unlocked state, Automation Mode readiness, and optional WDA process cleanup.

The private adapter provides `physicalDevice.labHealthCommand`. That command writes an `ios-device-lab-health/v1` receipt to `physicalDevice.labHealthReceiptPath` or to `artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json` by default.

The public receipt must use sanitized aliases and booleans only. It must not upload screenshots, raw device inventories, hardware identifiers, real device names, host identifiers, local paths, raw process lists, raw WDA sessions, accessibility trees, private logs, account content, or app-specific smoke details.
```

- [ ] **Step 4: Update adapter contract docs**

In `docs/adapter-contract.md`, add bullets in the `physicalDevice` field list:

```markdown
- `physicalDevice.labHealthCommand` is the private command for the reusable iOS device-lab health gate. It should prove lab readiness without installing or launching the app.
- `physicalDevice.labHealthReceiptPath` is the relative path where the private lab-health command writes an `ios-device-lab-health/v1` receipt. It defaults to `artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json`.
```

Add a short receipt paragraph:

```markdown
The `ios-device-lab-health/v1` receipt records only sanitized lab state: approved device alias, Xcode availability, `devicectl` availability, approved alias resolution, lock state, Automation Mode readiness, optional WDA process cleanliness, command class, event names, and withheld evidence classes.
```

- [ ] **Step 5: Dogfood privately with an approved iOS app repo**

Use a private adapter outside this repo. Run the new lab-health command against the preview iPhone and validate the private receipt locally:

```bash
python3 scripts/aak.py validate-ios-device-lab-health-adapter --adapter "$PRIVATE_ADAPTER_JSON" --json
python3 scripts/aak.py prepare-ios-device-lab-health --adapter "$PRIVATE_ADAPTER_JSON" --script "$PRIVATE_SCRIPT_PATH" --approval ios-device-lab-health --approval-ref private-preview-2026-07-08 --json
bash /tmp/aak-ios-device-lab-health.sh
python3 scripts/aak.py validate-ios-device-lab-health-receipt "$PRIVATE_RECEIPT_JSON" --adapter "$PRIVATE_ADAPTER_JSON" --approval-ref private-preview-2026-07-08 --json
```

Expected: private validation returns `ok: true`. Do not commit the private adapter, generated script, raw receipt, logs, screenshots, process listings, or paths.

- [ ] **Step 6: Add sanitized proof record**

Create `docs/proof-records/ios-device-lab-health-private-preview-2026-07-08.md` with privacy-safe summaries only:

```markdown
# iOS Device-Lab Health Private Preview Proof - 2026-07-08

## Scope

- Repository under test: private iOS app repo
- Device target: approved preview iPhone alias only
- Apple Agent Kit command class: `ios-device-lab-health`

## Result

- Adapter validation: passed
- Command preparation: passed
- Private lab-health command: passed
- Receipt validation: passed
- Physical device actions: true
- App install attempted: false
- App launch attempted: false

## Sanitized Observations

- Xcode available: true
- `devicectl` available: true
- Approved device alias resolved: true
- Device locked: false
- Automation Mode ready: true
- Optional WDA process cleanup/check: passed
- Uploaded artifacts: sanitized receipt only

## Withheld Evidence

- Raw device inventory
- Raw preflight log
- Raw process list
- Device identifiers, hardware IDs, real device names, host identifiers, local paths, signing details, account content, and private app metadata

## Strongest Attempted Disproof

Validated that the reusable lab lane was alive without installing or launching the app, without screenshots, without raw accessibility trees, without raw WDA session evidence, and without uploading raw device or host metadata.
```

Update `docs/proof-records/index.md` with:

```markdown
- [iOS device-lab health private preview - 2026-07-08](ios-device-lab-health-private-preview-2026-07-08.md)
```

- [ ] **Step 7: Add proof record to release validation**

In `scripts/validate-release.py`, add to `PROOF_RECORDS`:

```python
    "docs/proof-records/ios-device-lab-health-private-preview-2026-07-08.md",
```

- [ ] **Step 8: Run privacy and release checks**

Run:

```bash
rg -n "<private-detail-pattern>" docs/proof-records/ios-device-lab-health-private-preview-2026-07-08.md
python3 scripts/validate-release.py
```

Expected: `rg` returns no matches; release validation passes.

- [ ] **Step 9: Commit**

```bash
git add docs/adopting-ios-physical-device.md docs/adapter-contract.md docs/proof-records/index.md docs/proof-records/ios-device-lab-health-private-preview-2026-07-08.md scripts/validate-release.py
git commit -m "docs: add iOS device lab health proof"
```

### Task 5: Closeout Review, PR, CI, Merge

**Files:**
- Review all changed files.

- [ ] **Step 1: Run full proof**

Run:

```bash
python3 -m py_compile scripts/aak.py scripts/validate-release.py
python3 -m json.tool schemas/ios-device-lab-health.receipt.schema.json >/dev/null
python3 -m json.tool templates/ios-device-lab-health.receipt.example.json >/dev/null
python3 scripts/aak.py validate-ios-device-lab-health-adapter --adapter templates/adapter.example.json --json
python3 scripts/aak.py validate-ios-device-lab-health-receipt templates/ios-device-lab-health.receipt.example.json --adapter templates/adapter.example.json --approval-ref example-approval-001 --json
python3 scripts/validate-release.py
git diff --check
```

Expected: every command exits 0.

- [ ] **Step 2: Run closeout review**

Run:

```bash
skills/codex-pr-closeout-review/scripts/codex-pr-review --mode local --parallel-tests "python3 scripts/validate-release.py"
```

Expected: clean review. If findings are returned, fix only in-scope regressions, rerun focused proof, and rerun closeout once.

- [ ] **Step 3: Create branch and commit any remaining staged plan/docs**

If not already on a feature branch:

```bash
git switch -c codex/ios-device-lab-health-gate
```

If the plan file itself should ship with the implementation:

```bash
git add docs/superpowers/plans/2026-07-08-ios-device-lab-health-gate.md
git commit -m "docs: plan iOS device lab health gate"
```

- [ ] **Step 4: Push and open PR**

Run:

```bash
git push -u origin codex/ios-device-lab-health-gate
gh pr create --base main --head codex/ios-device-lab-health-gate --title "Add iOS device lab health gate" --body "## Summary
- add reusable iOS device-lab health adapter, prepare, and receipt validation
- add schema, example receipt, workflow template, and docs
- add sanitized private-preview proof record

## Proof
- python3 -m py_compile scripts/aak.py scripts/validate-release.py
- python3 -m json.tool schemas/ios-device-lab-health.receipt.schema.json >/dev/null
- python3 scripts/aak.py validate-ios-device-lab-health-adapter --adapter templates/adapter.example.json --json
- python3 scripts/aak.py validate-ios-device-lab-health-receipt templates/ios-device-lab-health.receipt.example.json --adapter templates/adapter.example.json --approval-ref example-approval-001 --json
- python3 scripts/validate-release.py
- skills/codex-pr-closeout-review/scripts/codex-pr-review --mode local --parallel-tests \"python3 scripts/validate-release.py\""
```

- [ ] **Step 5: Monitor and merge when green**

Run:

```bash
gh pr view --json number,url,mergeStateStatus,statusCheckRollup
gh pr checks --watch --interval 10
gh pr merge --squash --delete-branch
```

Expected: checks pass or no checks are reported and merge state is clean; PR merges into `main`.

## Self-Review

- Spec coverage: The plan covers adapter contract, CLI prepare/validate, receipt schema, receipt validation, workflow rendering, docs, release validation, private dogfood, sanitized proof record, closeout review, PR, and merge.
- Placeholder scan: No `TBD`, `TODO`, “implement later”, or “similar to” placeholders remain.
- Type consistency: The plan consistently uses `ios-device-lab-health/v1`, `ios-device-lab-health.receipt`, `labHealthCommand`, `labHealthReceiptPath`, `validate-ios-device-lab-health-adapter`, `prepare-ios-device-lab-health`, and `validate-ios-device-lab-health-receipt`.
