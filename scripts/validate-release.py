#!/usr/bin/env python3
"""Validate the public Apple Agent Kit v0 release surface."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    ".codex-plugin/plugin.json",
    ".claude-plugin/plugin.json",
    "AGENTS.md",
    "CHANGELOG.md",
    "LICENSE",
    "README.md",
    "docs/adapter-contract.md",
    "docs/adopting-ios-simulator-fixture-ui-smoke.md",
    "docs/adopting-ios-physical-device.md",
    "docs/adopting-macos-fixture-ui-smoke.md",
    "docs/install.md",
    "docs/manual-remote-pr-session.md",
    "docs/privacy-safe-evidence.md",
    "docs/private-adapter-rollout-checklist.md",
    "docs/slim-codex-autoreview.md",
    "docs/proof-records/index.md",
    "docs/v0-release-readiness.md",
    "scripts/aak.py",
    "skills/codex-autoreview/SKILL.md",
    "skills/codex-pr-closeout-review/SKILL.md",
    "skills/codex-pr-closeout-review/scripts/codex-pr-review",
    "skills/ios-simulator-fixture-ui-smoke/SKILL.md",
    "skills/macos-fixture-ui-smoke/SKILL.md",
    "schemas/fixture-ui-smoke.receipt.schema.json",
    "schemas/ios-physical-device.receipt.schema.json",
    "schemas/manual-remote-pr-session.job-request.schema.json",
    "schemas/manual-remote-pr-session.receipt.schema.json",
    "templates/adapter.example.json",
    "templates/fixture-ui-smoke-command.example.sh",
    "templates/fixture-ui-smoke.receipt.example.json",
    "templates/ios-simulator-fixture-ui-smoke.receipt.example.json",
    "templates/ios-physical-device.receipt.example.json",
    "templates/ios-physical-device-smoke.receipt.example.json",
    "templates/ios-physical-device-interaction.receipt.example.json",
    "templates/xcresult-summary.example.json",
    "templates/xcresult-tests.example.json",
    "templates/github-actions/ios-simulator-fixture-ui-smoke.yml",
    "templates/github-actions/ios-physical-device.yml",
    "templates/github-actions/macos-fixture-ui-smoke.yml",
    "templates/github-actions/manual-remote-pr-session.yml",
    "templates/manual-remote-pr-session.job-request.example.json",
    "templates/manual-remote-pr-session.receipt.example.json",
]

PROOF_RECORDS = [
    "docs/proof-records/foil-ios-ci-eligibility-2026-06-25.md",
    "docs/proof-records/foil-macos-ci-eligibility-2026-06-25.md",
    "docs/proof-records/prcard-ios-ci-eligibility-2026-06-27.md",
]

PRIVATE_KEY_SUFFIX = "PRIVATE " + "KEY"

FORBIDDEN_TEXT = [
    re.compile("BEGIN " + r"(RSA |OPENSSH |EC |DSA )?" + PRIVATE_KEY_SUFFIX),
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{20,}"),
    re.compile(re.escape("/Users/" + "neonwatty/")),
    re.compile("mac" + r"[- ]?mini[- ]?2", re.IGNORECASE),
]

FORBIDDEN_PATH_PARTS = {
    ".git",
    ".goalbuddy-board",
    "__pycache__",
    "DerivedData",
    "build",
    "artifacts",
}

TEXT_EXTENSIONS = {
    ".json",
    ".md",
    ".py",
    ".sh",
    ".txt",
    ".yml",
    ".yaml",
}

def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


def run(command: list[str], *, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        command,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout)
        sys.stderr.write(completed.stderr)
        fail("command failed: " + " ".join(command))
    return completed


def load_json(path: str) -> dict:
    full_path = ROOT / path
    try:
        value = json.loads(full_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"invalid JSON in {path}: {exc}")
    if not isinstance(value, dict):
        fail(f"{path} must contain a JSON object")
    return value


def conditional_matches_receipt(conditional: dict, receipt: dict) -> bool:
    condition = conditional.get("if", {})
    required = condition.get("required", [])
    properties = condition.get("properties", {})
    if not isinstance(required, list) or not isinstance(properties, dict):
        return False
    for key in required:
        key_schema = properties.get(key, {})
        if not isinstance(key_schema, dict) or "const" not in key_schema:
            return False
        if receipt.get(key) != key_schema["const"]:
            return False
    return True


def find_mode_conditional(schema: dict, mode: str) -> dict:
    for conditional in schema.get("allOf", []):
        if not isinstance(conditional, dict):
            continue
        mode_schema = (
            conditional.get("if", {})
            .get("properties", {})
            .get("mode", {})
        )
        if mode_schema.get("const") == mode:
            return conditional
    fail(f"iOS physical-device receipt schema must define {mode} conditional policy")


def evaluate_applicable_conditionals(schema: dict, receipt: dict) -> list[str]:
    mode = receipt.get("mode")
    if not isinstance(mode, str):
        return ["receipt.mode must be a string for targeted schema policy checks"]
    policy_errors: list[str] = []
    matched_any = False
    for conditional in schema.get("allOf", []):
        if not isinstance(conditional, dict) or not conditional_matches_receipt(conditional, receipt):
            continue
        matched_any = True
        then = conditional.get("then", {})
        for section_name, section_schema in then.get("properties", {}).items():
            if not isinstance(section_schema, dict):
                continue
            section_value = receipt.get(section_name)
            if section_schema.get("type") == "array" or "items" in section_schema:
                if not isinstance(section_value, list):
                    policy_errors.append(f"{section_name} must be an array for {mode} schema policy")
                    continue
                for contains_schema in section_schema.get("allOf", []):
                    expected_properties = (
                        contains_schema.get("contains", {}).get("properties", {})
                        if isinstance(contains_schema, dict)
                        else {}
                    )
                    if not isinstance(expected_properties, dict) or not expected_properties:
                        continue
                    matched_item = False
                    for item_value in section_value:
                        if not isinstance(item_value, dict):
                            continue
                        if all(
                            isinstance(property_schema, dict)
                            and "const" in property_schema
                            and item_value.get(key) == property_schema["const"]
                            for key, property_schema in expected_properties.items()
                        ):
                            matched_item = True
                            break
                    if not matched_item:
                        expected_summary = ", ".join(
                            f"{key}={property_schema['const']!r}"
                            for key, property_schema in expected_properties.items()
                            if isinstance(property_schema, dict) and "const" in property_schema
                        )
                        policy_errors.append(f"{section_name} must include item with {expected_summary} by {mode} schema policy")
                item_schema = section_schema.get("items", {})
                if not isinstance(item_schema, dict):
                    continue
                for index, item_value in enumerate(section_value):
                    item_path = f"{section_name}[{index}]"
                    if not isinstance(item_value, dict):
                        policy_errors.append(f"{item_path} must be an object for {mode} schema policy")
                        continue
                    for key in item_schema.get("required", []):
                        if key not in item_value:
                            policy_errors.append(f"{item_path}.{key} is required by {mode} schema policy")
                    for key, key_schema in item_schema.get("properties", {}).items():
                        if isinstance(key_schema, dict) and "const" in key_schema and item_value.get(key) != key_schema["const"]:
                            policy_errors.append(f"{item_path}.{key} must be {key_schema['const']!r} by {mode} schema policy")
                continue
            if not isinstance(section_value, dict):
                policy_errors.append(f"{section_name} must be an object for {mode} schema policy")
                continue
            for key in section_schema.get("required", []):
                if key not in section_value:
                    policy_errors.append(f"{section_name}.{key} is required by {mode} schema policy")
            for key, key_schema in section_schema.get("properties", {}).items():
                if isinstance(key_schema, dict) and "const" in key_schema and section_value.get(key) != key_schema["const"]:
                    policy_errors.append(f"{section_name}.{key} must be {key_schema['const']!r} by {mode} schema policy")
                if isinstance(key_schema, dict) and "allOf" in key_schema:
                    item_values = section_value.get(key)
                    if not isinstance(item_values, list):
                        policy_errors.append(f"{section_name}.{key} must be an array for {mode} schema policy")
                        continue
                    for contains_schema in key_schema.get("allOf", []):
                        expected_item = contains_schema.get("contains", {}).get("const") if isinstance(contains_schema, dict) else None
                        if expected_item is not None and expected_item not in item_values:
                            policy_errors.append(f"{section_name}.{key} must include {expected_item!r} by {mode} schema policy")
    if not matched_any:
        find_mode_conditional(schema, mode)
    return policy_errors


def check_required_files() -> None:
    missing = [path for path in REQUIRED_FILES + PROOF_RECORDS if not (ROOT / path).is_file()]
    if missing:
        fail("missing required files: " + ", ".join(missing))
    tracked_goals = subprocess.run(
        ["git", "ls-files", "docs/goals"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if tracked_goals.stdout.strip():
        fail("docs/goals must not be tracked in the public v0 release tree")
    tracked_files = subprocess.run(
        ["git", "ls-files"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    tracked_goalbuddy_boards = [
        path
        for path in tracked_files.stdout.splitlines()
        if ".goalbuddy-board" in Path(path).parts
    ]
    if tracked_goalbuddy_boards:
        fail(".goalbuddy-board must not be tracked in the public v0 release tree")


def check_manifests() -> None:
    codex = load_json(".codex-plugin/plugin.json")
    claude = load_json(".claude-plugin/plugin.json")
    if codex.get("name") != "apple-agent-kit":
        fail(".codex-plugin/plugin.json name must be apple-agent-kit")
    if claude.get("name") != "apple-agent-kit":
        fail(".claude-plugin/plugin.json name must be apple-agent-kit")
    if codex.get("version") != claude.get("version"):
        fail("Codex and Claude plugin versions must match")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", str(codex.get("version", ""))):
        fail("plugin version must be semver-like")
    if codex.get("skills") != "./skills/":
        fail("Codex manifest must point skills to ./skills/")


def check_cli() -> None:
    run(["python3", "scripts/aak.py", "validate-adapter", "templates/adapter.example.json", "--json"])
    load_json("schemas/fixture-ui-smoke.receipt.schema.json")
    with tempfile.TemporaryDirectory(prefix="aak-fixture-prepare-") as fixture_output:
        run([
            "python3",
            "scripts/aak.py",
            "prepare-fixture-ui-smoke",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(fixture_output) / "fixture-ui-smoke.sh"),
            "--approval",
            "fixture-ui-smoke",
            "--json",
        ])
        run([
            "python3",
            "scripts/aak.py",
            "prepare-fixture-ui-smoke",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(fixture_output) / "ios-simulator-fixture-ui-smoke.sh"),
            "--approval",
            "fixture-ui-smoke",
            "--platform",
            "ios",
            "--json",
        ])
    with tempfile.TemporaryDirectory(prefix="aak-fixture-command-") as fixture_output:
        receipt_path = Path(fixture_output) / "artifacts" / "fixture-ui-smoke" / "fixture-ui-smoke.receipt.json"
        log_path = Path(fixture_output) / "artifacts" / "fixture-ui-smoke" / "fixture.log"
        subprocess.run(
            ["bash", str(ROOT / "templates" / "fixture-ui-smoke-command.example.sh")],
            cwd=fixture_output,
            check=True,
            env={
                **os.environ,
                "AAK_FIXTURE_RECEIPT_PATH": str(receipt_path.relative_to(fixture_output)),
                "AAK_FIXTURE_LOG_PATH": str(log_path.relative_to(fixture_output)),
            },
        )
        run(["python3", "scripts/aak.py", "validate-fixture-ui-smoke-receipt", str(receipt_path), "--json"])
    run(["python3", "scripts/aak.py", "validate-fixture-ui-smoke-receipt", "templates/fixture-ui-smoke.receipt.example.json", "--json"])
    run(["python3", "scripts/aak.py", "validate-fixture-ui-smoke-receipt", "templates/ios-simulator-fixture-ui-smoke.receipt.example.json", "--json"])
    physical_receipt_schema = load_json("schemas/ios-physical-device.receipt.schema.json")
    with tempfile.TemporaryDirectory(prefix="aak-physical-prepare-") as physical_output:
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-physical-device",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(physical_output) / "ios-physical-device.sh"),
            "--approval",
            "ios-physical-device",
            "--approval-ref",
            "example-approval-001",
            "--mode",
            "readiness",
            "--json",
        ])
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
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as physical_private_env_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["privateEnv"] = {
            "EXAMPLE_SIGNING_TEAM": "${{ secrets.EXAMPLE_SIGNING_TEAM }}",
            "EXAMPLE_XCODEBUILD_EXTRA_ARGS": "-allowProvisioningUpdates",
        }
        json.dump(modified, physical_private_env_adapter)
        physical_private_env_adapter.flush()
        run([
            "python3",
            "scripts/aak.py",
            "validate-ios-physical-device-adapter",
            "--adapter",
            physical_private_env_adapter.name,
            "--mode",
            "smoke",
            "--json",
        ])
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_physical_private_env_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["privateEnv"] = {
            "bad-env-name": "${{ secrets.EXAMPLE_SIGNING_TEAM }}",
        }
        json.dump(modified, bad_physical_private_env_adapter)
        bad_physical_private_env_adapter.flush()
        bad_private_env = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                bad_physical_private_env_adapter.name,
                "--mode",
                "smoke",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if bad_private_env.returncode == 0:
        fail("physical-device privateEnv must reject unsanitized environment variable names")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as stale_physical_adapter:
        modified = load_json("templates/adapter.example.json")
        modified.pop("physicalDevice", None)
        json.dump(modified, stale_physical_adapter)
        stale_physical_adapter.flush()
        stale_adapter = subprocess.run(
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
    if stale_adapter.returncode == 0:
        fail("physical-device adapter validation must reject stale adapters without physicalDevice")
    if "iOS physical-device adapter contract failed" not in stale_adapter.stderr:
        fail("physical-device adapter validation must print the stale adapter remediation message")
    try:
        stale_adapter_payload = json.loads(stale_adapter.stdout)
    except json.JSONDecodeError as exc:
        fail(f"physical-device adapter validation must emit JSON for stale adapters: {exc}")
    if "path" in stale_adapter_payload:
        fail("physical-device adapter validation must not publish resolved adapter paths on contract failures")
    with tempfile.TemporaryDirectory(prefix="aak-missing-adapter-") as missing_adapter_dir:
        missing_adapter_path = Path(missing_adapter_dir) / "private-adapter.json"
        missing_adapter = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                str(missing_adapter_path),
                "--mode",
                "readiness",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_adapter.returncode == 0:
        fail("physical-device adapter validation must reject missing adapters")
    missing_adapter_output = missing_adapter.stdout + missing_adapter.stderr
    if str(missing_adapter_path) in missing_adapter_output or str(missing_adapter_path.resolve()) in missing_adapter_output:
        fail("physical-device adapter validation must not publish missing adapter paths")
    run(["python3", "scripts/aak.py", "validate-ios-physical-device-receipt", "templates/ios-physical-device.receipt.example.json", "--json"])
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-physical-device-receipt",
        "templates/ios-physical-device.receipt.example.json",
        "--adapter",
        "templates/adapter.example.json",
        "--mode",
        "readiness",
        "--approval-ref",
        "example-approval-001",
        "--json",
    ])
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
    physical_receipt = load_json("templates/ios-physical-device.receipt.example.json")
    physical_smoke_receipt = load_json("templates/ios-physical-device-smoke.receipt.example.json")
    physical_interaction_receipt = load_json("templates/ios-physical-device-interaction.receipt.example.json")
    if evaluate_applicable_conditionals(physical_receipt_schema, physical_receipt):
        fail("physical-device readiness fixture must satisfy readiness schema policy")
    smoke_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_smoke_receipt)
    if smoke_schema_errors:
        fail("physical-device smoke fixture must satisfy smoke schema policy: " + "; ".join(smoke_schema_errors))
    interaction_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_interaction_receipt)
    if interaction_schema_errors:
        fail("physical-device interaction fixture must satisfy interaction schema policy: " + "; ".join(interaction_schema_errors))
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_alias:
        modified = json.loads(json.dumps(physical_receipt))
        modified["target"]["deviceAlias"] = "other-preview"
        json.dump(modified, bad_alias)
        bad_alias.flush()
        mismatch = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_alias.name,
                "--adapter",
                "templates/adapter.example.json",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if mismatch.returncode == 0:
        fail("physical-device receipt validation must reject adapter target mismatches")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_preflight:
        modified = json.loads(json.dumps(physical_receipt))
        modified["preflight"]["automationModeReady"] = False
        json.dump(modified, bad_preflight)
        bad_preflight.flush()
        preflight = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_preflight.name,
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if preflight.returncode == 0:
        fail("physical-device receipt validation must reject succeeded receipts without Automation Mode readiness")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_approval:
        json.dump(physical_receipt, bad_approval)
        bad_approval.flush()
        approval = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_approval.name,
                "--approval-ref",
                "different-approval",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if approval.returncode == 0:
        fail("physical-device receipt validation must reject approval reference mismatches")
    unsafe_approval = subprocess.run(
        [
            "python3",
            "scripts/aak.py",
            "prepare-ios-physical-device",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(tempfile.gettempdir()) / "aak-unsafe-approval.sh"),
            "--approval",
            "ios-physical-device",
            "--approval-ref",
            "https://example.invalid/private-ticket",
            "--mode",
            "readiness",
            "--json",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if unsafe_approval.returncode == 0:
        fail("physical-device preparation must reject unsafe approval references")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_readiness:
        modified = json.loads(json.dumps(physical_receipt))
        modified["target"]["installAttempted"] = True
        json.dump(modified, bad_readiness)
        bad_readiness.flush()
        readiness = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_readiness.name,
                "--mode",
                "readiness",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if readiness.returncode == 0:
        fail("physical-device receipt validation must reject install attempts in readiness mode")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_screenshot_policy:
        modified = json.loads(json.dumps(physical_receipt))
        modified["privacy"]["screenshots"] = "sterile-only"
        json.dump(modified, bad_screenshot_policy)
        bad_screenshot_policy.flush()
        screenshot_policy = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_screenshot_policy.name,
                "--mode",
                "readiness",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if screenshot_policy.returncode == 0:
        fail("physical-device receipt validation must reject screenshot policy in readiness mode")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_smoke_wda:
        modified = json.loads(json.dumps(physical_smoke_receipt))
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
    modified = json.loads(json.dumps(physical_smoke_receipt))
    modified["target"]["wdaAttempted"] = True
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject smoke WDA attempts")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_smoke_attempts:
        modified = json.loads(json.dumps(physical_smoke_receipt))
        modified["target"]["installAttempted"] = False
        modified["target"]["launchAttempted"] = False
        json.dump(modified, bad_smoke_attempts)
        bad_smoke_attempts.flush()
        smoke_attempts = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_smoke_attempts.name,
                "--mode",
                "smoke",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if smoke_attempts.returncode == 0:
        fail("physical-device smoke receipts must reject succeeded receipts without install and launch attempts")
    modified = json.loads(json.dumps(physical_smoke_receipt))
    modified["target"]["installAttempted"] = False
    modified["target"]["launchAttempted"] = False
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded smoke receipts without install and launch attempts")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_smoke_command:
        modified = json.loads(json.dumps(physical_smoke_receipt))
        modified["commands"][0]["result"] = "failed"
        modified["commands"][0]["exitCode"] = 1
        json.dump(modified, bad_smoke_command)
        bad_smoke_command.flush()
        smoke_command = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_smoke_command.name,
                "--mode",
                "smoke",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if smoke_command.returncode == 0:
        fail("physical-device smoke receipts must reject succeeded receipts with failed commands")
    modified = json.loads(json.dumps(physical_smoke_receipt))
    modified["commands"][0]["result"] = "failed"
    modified["commands"][0]["exitCode"] = 1
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded smoke receipts with failed commands")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_smoke_events:
        modified = json.loads(json.dumps(physical_smoke_receipt))
        modified["evidence"]["expectedEvents"] = [
            event
            for event in modified["evidence"]["expectedEvents"]
            if event not in {"approved-app-installed", "approved-app-launched"}
        ]
        modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
        json.dump(modified, bad_smoke_events)
        bad_smoke_events.flush()
        smoke_events = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_smoke_events.name,
                "--mode",
                "smoke",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if smoke_events.returncode == 0:
        fail("physical-device smoke receipts must reject succeeded receipts without install and launch evidence events")
    modified = json.loads(json.dumps(physical_smoke_receipt))
    modified["evidence"]["expectedEvents"] = [
        event
        for event in modified["evidence"]["expectedEvents"]
        if event not in {"approved-app-installed", "approved-app-launched"}
    ]
    modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded smoke receipts without install and launch evidence events")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_smoke_screenshot_policy:
        modified = json.loads(json.dumps(physical_smoke_receipt))
        modified["privacy"]["screenshots"] = "sterile-only"
        json.dump(modified, bad_smoke_screenshot_policy)
        bad_smoke_screenshot_policy.flush()
        smoke_screenshot_policy = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_smoke_screenshot_policy.name,
                "--mode",
                "smoke",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if smoke_screenshot_policy.returncode == 0:
        fail("physical-device smoke receipts must reject screenshot policy until sterile screenshot policy is promoted")
    modified = json.loads(json.dumps(physical_smoke_receipt))
    modified["privacy"]["screenshots"] = "sterile-only"
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject smoke screenshot policy")
    modified = json.loads(json.dumps(physical_interaction_receipt))
    modified["result"] = "failed"
    modified["target"]["wdaAttempted"] = True
    modified["privacy"]["screenshots"] = "sterile-only"
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject interaction WDA and screenshot policy regardless of result")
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
    modified = json.loads(json.dumps(physical_interaction_receipt))
    modified["evidence"]["expectedEvents"] = [
        event
        for event in modified["evidence"]["expectedEvents"]
        if event != "approved-app-interacted"
    ]
    modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded interaction receipts without an approved interaction event")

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
    modified = json.loads(json.dumps(physical_interaction_receipt))
    modified["commands"] = [
        command
        for command in modified["commands"]
        if command.get("class") != "ios-physical-interaction"
    ]
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded interaction receipts without an interaction command")
    adopting_physical = (ROOT / "docs" / "adopting-ios-physical-device.md").read_text(encoding="utf-8")
    adapter_contract = (ROOT / "docs" / "adapter-contract.md").read_text(encoding="utf-8")
    if "interactionCommand" not in adopting_physical or "approved-app-interacted" not in adopting_physical:
        fail("iOS physical-device adoption docs must document interaction promotion")
    if "physicalDevice.interactionCommand" not in adapter_contract:
        fail("adapter contract docs must document physicalDevice.interactionCommand")
    run([
        "python3",
        "scripts/aak.py",
        "assert-xcresult",
        "--summary-json",
        "templates/xcresult-summary.example.json",
        "--expect-test",
        "testFixtureViewAppears",
        "--expect-test",
        "testFixtureButtonUpdatesLabel",
        "--require-success",
        "--json",
    ])
    run([
        "python3",
        "scripts/aak.py",
        "assert-xcresult",
        "--summary-json",
        "templates/xcresult-tests.example.json",
        "--expect-test",
        "testFixtureViewAppears",
        "--expect-test",
        "FixtureUITests/FixtureUITests/testFixtureButtonUpdatesLabel",
        "--require-success",
        "--json",
    ])
    missing_test = subprocess.run(
        [
            "python3",
            "scripts/aak.py",
            "assert-xcresult",
            "--summary-json",
            "templates/xcresult-summary.example.json",
            "--expect-test",
            "testMissingFixtureAssertion",
            "--require-success",
            "--json",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if missing_test.returncode == 0:
        fail("assert-xcresult must fail when an expected test is absent")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as superstring_summary:
        json.dump(
            {
                "result": "Passed",
                "failedTests": 0,
                "passedTests": 1,
                "tests": [
                    {
                        "name": "testFixtureViewAppearsInCompactMode",
                        "result": "Passed",
                    }
                ],
            },
            superstring_summary,
        )
        superstring_summary.flush()
        superstring_test = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "assert-xcresult",
                "--summary-json",
                superstring_summary.name,
                "--expect-test",
                "testFixtureViewAppears",
                "--require-success",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if superstring_test.returncode == 0:
        fail("assert-xcresult must not match expected tests by superstring")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as full_id_superstring_summary:
        json.dump(
            {
                "result": "Passed",
                "failedTests": 0,
                "passedTests": 1,
                "tests": [
                    {
                        "nodeIdentifierURL": (
                            "test://com.apple.xcode/FixtureApp/FixtureUITests/"
                            "FixtureUITests/testFixtureViewAppearsInCompactMode"
                        ),
                        "result": "Passed",
                    }
                ],
            },
            full_id_superstring_summary,
        )
        full_id_superstring_summary.flush()
        full_id_superstring_test = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "assert-xcresult",
                "--summary-json",
                full_id_superstring_summary.name,
                "--expect-test",
                "FixtureUITests/FixtureUITests/testFixtureViewAppears",
                "--require-success",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if full_id_superstring_test.returncode == 0:
        fail("assert-xcresult must not match full expected test IDs by superstring")
    run(["python3", "scripts/aak.py", "validate-manual-remote-job", "templates/manual-remote-pr-session.job-request.example.json", "--json"])
    run(["python3", "scripts/aak.py", "validate-manual-remote-receipt", "templates/manual-remote-pr-session.receipt.example.json", "--json"])
    run(["python3", "scripts/aak.py", "inspect", "--repo", ".", "--adapter", "templates/adapter.example.json", "--json"])
    run(["python3", "skills/codex-pr-closeout-review/scripts/codex-pr-review", "--self-test"])
    with tempfile.TemporaryDirectory(prefix="aak-release-render-") as output:
        completed = run(
            [
                "python3",
                "scripts/aak.py",
                "render-workflows",
                "--adapter",
                "templates/adapter.example.json",
                "--output",
                output,
                "--force",
            ]
        )
        payload = json.loads(completed.stdout)
        if payload.get("physical_device_actions") is not False:
            fail("render receipt must assert physical_device_actions=false")
        receipt = Path(output) / "render-receipt.json"
        if not receipt.is_file():
            fail("render workflow receipt was not created")
        fixture_workflow = Path(output) / "macos-fixture-ui-smoke.yml"
        if not fixture_workflow.is_file():
            fail("fixture UI smoke workflow was not rendered")
        fixture_workflow_text = fixture_workflow.read_text(encoding="utf-8")
        if "runs-on: [self-hosted, macOS, apple-agent-kit]" not in fixture_workflow_text:
            fail("fixture UI smoke workflow did not render macOS runner labels")
        if "id: validate-fixture-receipt" not in fixture_workflow_text:
            fail("fixture UI smoke workflow must identify the receipt validation step")
        if "Reset fixture UI smoke receipt" not in fixture_workflow_text:
            fail("fixture UI smoke workflow must remove stale receipts before running")
        if "steps.validate-fixture-receipt.outcome == 'success'" not in fixture_workflow_text:
            fail("fixture UI smoke workflow must gate evidence upload on receipt validation")
        ios_fixture_workflow = Path(output) / "ios-simulator-fixture-ui-smoke.yml"
        if not ios_fixture_workflow.is_file():
            fail("iOS simulator fixture UI smoke workflow was not rendered")
        ios_fixture_workflow_text = ios_fixture_workflow.read_text(encoding="utf-8")
        if "runs-on: macos-15" not in ios_fixture_workflow_text:
            fail("iOS simulator fixture UI smoke workflow did not render macOS runner")
        if "id: validate-fixture-receipt" not in ios_fixture_workflow_text:
            fail("iOS simulator fixture UI smoke workflow must identify the receipt validation step")
        if "Reset fixture UI smoke receipt" not in ios_fixture_workflow_text:
            fail("iOS simulator fixture UI smoke workflow must remove stale receipts before running")
        if "steps.validate-fixture-receipt.outcome == 'success'" not in ios_fixture_workflow_text:
            fail("iOS simulator fixture UI smoke workflow must gate evidence upload on receipt validation")
        ios_eligibility_workflow = Path(output) / "ios-ci-eligibility.yml"
        if not ios_eligibility_workflow.is_file():
            fail("iOS eligibility workflow was not rendered")
        if "check-xcode --adapter .apple-agent-kit.json --platform ios --json" not in ios_eligibility_workflow.read_text(encoding="utf-8"):
            fail("iOS eligibility workflow must render adapter-aware Xcode readiness")
        ios_physical_workflow = Path(output) / "ios-physical-device.yml"
        if not ios_physical_workflow.is_file():
            fail("iOS physical-device workflow was not rendered")
        ios_physical_workflow_text = ios_physical_workflow.read_text(encoding="utf-8")
        if "prepare-ios-physical-device" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must prepare the adapter-gated command")
        if "validate-ios-physical-device-adapter" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must validate the adapter contract before command preparation")
        if "validate-ios-physical-device-receipt" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must validate the receipt")
        if "options: [readiness, smoke, interaction]" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must expose interaction dispatch mode")
        if "ref: main" in ios_physical_workflow_text:
            fail("iOS physical-device workflow must not checkout mutable Apple Agent Kit main")
        if "ref: 0123456789abcdef0123456789abcdef01234567" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must render a pinned Apple Agent Kit ref")
        reset_index = ios_physical_workflow_text.find("Reset iOS physical-device receipt")
        xcode_index = ios_physical_workflow_text.find("Xcode readiness")
        if reset_index < 0 or xcode_index < 0 or reset_index > xcode_index:
            fail("iOS physical-device workflow must reset stale receipts before failure-prone preflight steps")
        validate_physical_adapter_index = ios_physical_workflow_text.find("Validate iOS physical-device adapter")
        prepare_physical_index = ios_physical_workflow_text.find("Prepare iOS physical-device command")
        if (
            validate_physical_adapter_index < 0
            or prepare_physical_index < 0
            or validate_physical_adapter_index > prepare_physical_index
        ):
            fail("iOS physical-device workflow must validate the adapter contract before preparing the command")
        if "approval_ref" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must require a private approval reference")
        if "--mode \"$AAK_DISPATCH_MODE\"" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must bind receipt validation to dispatch mode")
        if "--approval-ref \"$AAK_DISPATCH_APPROVAL_REF\"" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must bind receipt validation to dispatch approval reference")
        if "EXAMPLE_SIGNING_TEAM: ${{ secrets.EXAMPLE_SIGNING_TEAM }}" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must render adapter-declared private env on the command step")
        run_physical_index = ios_physical_workflow_text.find("Run iOS physical-device command")
        rendered_private_env_index = ios_physical_workflow_text.find("EXAMPLE_SIGNING_TEAM: ${{ secrets.EXAMPLE_SIGNING_TEAM }}")
        validate_receipt_index = ios_physical_workflow_text.find("Validate iOS physical-device receipt")
        if (
            run_physical_index < 0
            or rendered_private_env_index < run_physical_index
            or (validate_receipt_index >= 0 and rendered_private_env_index > validate_receipt_index)
        ):
            fail("iOS physical-device private env must be scoped to the command step")
        if '--approval "${{ github.event.inputs.approval }}"' in ios_physical_workflow_text:
            fail("iOS physical-device workflow must not interpolate approval directly into shell commands")
        if '--approval-ref "${{ github.event.inputs.approval_ref }}"' in ios_physical_workflow_text:
            fail("iOS physical-device workflow must not interpolate approval_ref directly into shell commands")
        if '--mode "${{ github.event.inputs.mode }}"' in ios_physical_workflow_text:
            fail("iOS physical-device workflow must not interpolate mode directly into shell commands")
        if "steps.validate-physical-receipt.outcome == 'success'" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must gate receipt and evidence uploads on receipt validation")


def iter_public_text_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        rel_parts = path.relative_to(ROOT).parts
        if rel_parts[:2] == ("docs", "goals"):
            continue
        if any(part in FORBIDDEN_PATH_PARTS for part in rel_parts):
            continue
        if path.is_file() and path.suffix in TEXT_EXTENSIONS:
            files.append(path)
    return files


def check_leakage() -> None:
    offenders: list[str] = []
    for path in iter_public_text_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern in FORBIDDEN_TEXT:
            if pattern.search(text):
                offenders.append(str(path.relative_to(ROOT)))
                break
    if offenders:
        fail("possible private leakage in: " + ", ".join(sorted(offenders)))


def check_optional_external_validators() -> None:
    if shutil.which("claude"):
        run(["claude", "plugin", "validate", ".", "--strict"])


def main() -> int:
    check_required_files()
    check_manifests()
    check_cli()
    check_leakage()
    check_optional_external_validators()
    print("Apple Agent Kit v0 release validation passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
