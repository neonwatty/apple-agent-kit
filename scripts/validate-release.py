#!/usr/bin/env python3
"""Validate the public Apple Agent Kit v0 release surface."""

from __future__ import annotations

import hashlib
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
    "schemas/ios-device-lab-health.receipt.schema.json",
    "schemas/manual-remote-pr-session.job-request.schema.json",
    "schemas/manual-remote-pr-session.receipt.schema.json",
    "templates/adapter.example.json",
    "templates/fixture-ui-smoke-command.example.sh",
    "templates/fixture-ui-smoke.receipt.example.json",
    "templates/ios-simulator-fixture-ui-smoke.receipt.example.json",
    "templates/ios-physical-device.receipt.example.json",
    "templates/ios-physical-device-smoke.receipt.example.json",
    "templates/ios-physical-device-interaction.receipt.example.json",
    "templates/ios-physical-device-visual.receipt.example.json",
    "templates/ios-physical-device-accessibility.receipt.example.json",
    "templates/ios-physical-device-wda.receipt.example.json",
    "templates/ios-physical-device-matrix.receipt.example.json",
    "templates/ios-device-lab-health.receipt.example.json",
    "templates/xcresult-summary.example.json",
    "templates/xcresult-tests.example.json",
    "templates/github-actions/ios-simulator-fixture-ui-smoke.yml",
    "templates/github-actions/ios-physical-device.yml",
    "templates/github-actions/ios-device-lab-health.yml",
    "templates/github-actions/macos-fixture-ui-smoke.yml",
    "templates/github-actions/manual-remote-pr-session.yml",
    "templates/manual-remote-pr-session.job-request.example.json",
    "templates/manual-remote-pr-session.receipt.example.json",
]

PROOF_RECORDS = [
    "docs/proof-records/foil-ios-ci-eligibility-2026-06-25.md",
    "docs/proof-records/foil-macos-ci-eligibility-2026-06-25.md",
    "docs/proof-records/prcard-ios-ci-eligibility-2026-06-27.md",
    "docs/proof-records/ios-device-lab-health-private-preview-2026-07-08.md",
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
        if not isinstance(key_schema, dict):
            return False
        if "const" in key_schema and receipt.get(key) != key_schema["const"]:
            return False
        if "enum" in key_schema and receipt.get(key) not in key_schema["enum"]:
            return False
        if "const" not in key_schema and "enum" not in key_schema:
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
        not_schema = then.get("not")
        if isinstance(not_schema, dict):
            disallowed_required = not_schema.get("required", [])
            if isinstance(disallowed_required, list) and all(key in receipt for key in disallowed_required):
                policy_errors.append(
                    ", ".join(str(key) for key in disallowed_required)
                    + f" must be absent by {mode} schema policy"
                )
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
                if isinstance(key_schema, dict) and "contains" in key_schema:
                    item_values = section_value.get(key)
                    if not isinstance(item_values, list):
                        policy_errors.append(f"{section_name}.{key} must be an array for {mode} schema policy")
                        continue
                    contains_schema = key_schema.get("contains", {})
                    expected_item = contains_schema.get("const") if isinstance(contains_schema, dict) else None
                    if expected_item is not None and expected_item not in item_values:
                        policy_errors.append(f"{section_name}.{key} must include {expected_item!r} by {mode} schema policy")
                        continue
                    expected_properties = (
                        contains_schema.get("properties", {})
                        if isinstance(contains_schema, dict)
                        else {}
                    )
                    if not isinstance(expected_properties, dict) or not expected_properties:
                        continue
                    matched_item = False
                    for item_value in item_values:
                        if not isinstance(item_value, dict):
                            continue
                        if all(
                            isinstance(property_schema, dict)
                            and "const" in property_schema
                            and item_value.get(item_key) == property_schema["const"]
                            for item_key, property_schema in expected_properties.items()
                        ):
                            matched_item = True
                            break
                    if not matched_item:
                        expected_summary = ", ".join(
                            f"{item_key}={property_schema['const']!r}"
                            for item_key, property_schema in expected_properties.items()
                            if isinstance(property_schema, dict) and "const" in property_schema
                        )
                        policy_errors.append(f"{section_name}.{key} must include item with {expected_summary} by {mode} schema policy")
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
    lab_health_schema = load_json("schemas/ios-device-lab-health.receipt.schema.json")
    with tempfile.TemporaryDirectory(prefix="aak-physical-prepare-") as physical_output:
        physical_script = Path(physical_output) / "ios-physical-device.sh"
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-physical-device",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(physical_script),
            "--approval",
            "ios-physical-device",
            "--approval-ref",
            "example-approval-001",
            "--mode",
            "readiness",
            "--json",
        ])
        physical_script_text = physical_script.read_text(encoding="utf-8")
        if "export EXAMPLE_SIGNING_TEAM=" not in physical_script_text:
            fail("iOS physical-device preparation must export adapter-declared private env")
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
    with tempfile.TemporaryDirectory(prefix="aak-physical-visual-prepare-") as visual_output:
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-physical-device",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(visual_output) / "ios-physical-visual.sh"),
            "--approval",
            "ios-physical-device",
            "--approval-ref",
            "example-approval-001",
            "--mode",
            "visual",
            "--json",
        ])
    with tempfile.TemporaryDirectory(prefix="aak-physical-accessibility-prepare-") as accessibility_output:
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-physical-device",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(accessibility_output) / "ios-physical-accessibility.sh"),
            "--approval",
            "ios-physical-device",
            "--approval-ref",
            "example-approval-001",
            "--mode",
            "accessibility",
            "--json",
        ])
    with tempfile.TemporaryDirectory(prefix="aak-physical-wda-prepare-") as wda_output:
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-physical-device",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(wda_output) / "ios-physical-wda.sh"),
            "--approval",
            "ios-physical-device",
            "--approval-ref",
            "example-approval-001",
            "--mode",
            "wda",
            "--json",
        ])
    with tempfile.TemporaryDirectory(prefix="aak-physical-matrix-prepare-") as matrix_output:
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-physical-device",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(Path(matrix_output) / "ios-physical-matrix.sh"),
            "--approval",
            "ios-physical-device",
            "--approval-ref",
            "example-approval-001",
            "--mode",
            "matrix",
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
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_visual_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"].pop("visualCommand", None)
        json.dump(modified, missing_visual_adapter)
        missing_visual_adapter.flush()
        missing_visual = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_visual_adapter.name,
                "--mode",
                "visual",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_visual.returncode == 0:
        fail("physical-device visual mode must require adapter.physicalDevice.visualCommand")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_accessibility_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"].pop("accessibilityCommand", None)
        json.dump(modified, missing_accessibility_adapter)
        missing_accessibility_adapter.flush()
        missing_accessibility = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_accessibility_adapter.name,
                "--mode",
                "accessibility",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_accessibility.returncode == 0:
        fail("physical-device accessibility mode must require adapter.physicalDevice.accessibilityCommand")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_wda_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"].pop("wdaCommand", None)
        json.dump(modified, missing_wda_adapter)
        missing_wda_adapter.flush()
        missing_wda = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_wda_adapter.name,
                "--mode",
                "wda",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_wda.returncode == 0:
        fail("physical-device WDA mode must require adapter.physicalDevice.wdaCommand")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_wda_opt_in_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["wdaOptIn"] = False
        json.dump(modified, missing_wda_opt_in_adapter)
        missing_wda_opt_in_adapter.flush()
        missing_wda_opt_in = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_wda_opt_in_adapter.name,
                "--mode",
                "wda",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_wda_opt_in.returncode == 0:
        fail("physical-device WDA mode must require explicit wdaOptIn")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_matrix_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"].pop("matrixCommand", None)
        json.dump(modified, missing_matrix_adapter)
        missing_matrix_adapter.flush()
        missing_matrix = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_matrix_adapter.name,
                "--mode",
                "matrix",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_matrix.returncode == 0:
        fail("physical-device matrix mode must require adapter.physicalDevice.matrixCommand")
    with tempfile.TemporaryDirectory(prefix="aak-lab-health-prepare-") as lab_output:
        lab_health_script = Path(lab_output) / "ios-device-lab-health.sh"
        run([
            "python3",
            "scripts/aak.py",
            "prepare-ios-device-lab-health",
            "--adapter",
            "templates/adapter.example.json",
            "--script",
            str(lab_health_script),
            "--approval",
            "ios-device-lab-health",
            "--approval-ref",
            "example-approval-001",
            "--json",
        ])
        lab_health_script_text = lab_health_script.read_text(encoding="utf-8")
        if "AAK_LAB_HEALTH_DEVICE_NAME=" not in lab_health_script_text:
            fail("iOS device-lab health preparation must export the approved physical device name")
        if "export EXAMPLE_SIGNING_TEAM=" not in lab_health_script_text:
            fail("iOS device-lab health preparation must export adapter-declared private env")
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
        fail("iOS device-lab health receipt example must use schemaVersion ios-device-lab-health/v1")
    lab_health_properties = lab_health_schema.get("properties")
    if not isinstance(lab_health_properties, dict) or "lab" not in lab_health_properties:
        fail("iOS device-lab health receipt schema must define lab properties")
    lab_base_expected_events = (
        lab_health_properties
        .get("evidence", {})
        .get("properties", {})
        .get("expectedEvents", {})
    )
    if lab_base_expected_events.get("maxItems") != 5 or "enum" not in lab_base_expected_events.get("items", {}):
        fail("iOS device-lab health schema must restrict all expectedEvents to the public event vocabulary")
    lab_success_expected_events = (
        lab_health_schema.get("allOf", [{}])[0]
        .get("then", {})
        .get("properties", {})
        .get("evidence", {})
        .get("properties", {})
        .get("expectedEvents", {})
    )
    if lab_success_expected_events.get("maxItems") != 5:
        fail("iOS device-lab health schema must keep succeeded expectedEvents fixed to the public event set")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as locked_lab_receipt:
        modified = load_json("templates/ios-device-lab-health.receipt.example.json")
        modified["lab"]["deviceLocked"] = True
        json.dump(modified, locked_lab_receipt)
        locked_lab_receipt.flush()
        locked_lab = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                locked_lab_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if locked_lab.returncode == 0:
        fail("iOS device-lab health receipt validation must reject a locked device on succeeded receipts")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as lab_artifact_receipt:
        modified = load_json("templates/ios-device-lab-health.receipt.example.json")
        modified["evidence"]["artifacts"] = [
            {
                "label": "claimed-lab-artifact",
                "path": "artifacts/ios-device-lab-health/claimed.json",
                "sha256": "0" * 64,
                "sizeBytes": 0,
            }
        ]
        json.dump(modified, lab_artifact_receipt)
        lab_artifact_receipt.flush()
        lab_artifact = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                lab_artifact_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if lab_artifact.returncode == 0:
        fail("iOS device-lab health receipts must be receipt-only and reject evidence artifacts")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as extra_lab_event_receipt:
        modified = load_json("templates/ios-device-lab-health.receipt.example.json")
        modified["evidence"]["expectedEvents"].append("private-extra-event")
        modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
        json.dump(modified, extra_lab_event_receipt)
        extra_lab_event_receipt.flush()
        extra_lab_event = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                extra_lab_event_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if extra_lab_event.returncode == 0:
        fail("iOS device-lab health receipts must reject non-public expected events")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as failed_extra_lab_event_receipt:
        modified = load_json("templates/ios-device-lab-health.receipt.example.json")
        modified["result"] = "failed"
        modified["commands"][0]["result"] = "failed"
        modified["commands"][0]["exitCode"] = 1
        modified["evidence"]["expectedEvents"] = ["xcode-available", "private-extra-event"]
        modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
        json.dump(modified, failed_extra_lab_event_receipt)
        failed_extra_lab_event_receipt.flush()
        failed_extra_lab_event = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                failed_extra_lab_event_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if failed_extra_lab_event.returncode == 0:
        fail("iOS device-lab health failed receipts must reject non-public expected events")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as malformed_lab_event_receipt:
        modified = load_json("templates/ios-device-lab-health.receipt.example.json")
        modified["evidence"]["expectedEvents"] = [{"private": "event"}]
        modified["evidence"]["observedEventCount"] = 1
        json.dump(modified, malformed_lab_event_receipt)
        malformed_lab_event_receipt.flush()
        malformed_lab_event = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                malformed_lab_event_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if malformed_lab_event.returncode == 0:
        fail("iOS device-lab health receipts must reject malformed expected events")
    try:
        malformed_lab_event_payload = json.loads(malformed_lab_event.stdout)
    except json.JSONDecodeError as exc:
        fail(f"iOS device-lab health malformed expected events must return JSON errors: {exc}")
    if malformed_lab_event_payload.get("ok") is not False:
        fail("iOS device-lab health malformed expected events must report structured validation failure")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as failed_lab_command_receipt:
        modified = load_json("templates/ios-device-lab-health.receipt.example.json")
        modified["commands"][0]["result"] = "failed"
        modified["commands"][0]["exitCode"] = 1
        json.dump(modified, failed_lab_command_receipt)
        failed_lab_command_receipt.flush()
        failed_lab_command = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                failed_lab_command_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if failed_lab_command.returncode == 0:
        fail("iOS device-lab health receipt validation must reject failed commands on succeeded receipts")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_app_installed_receipt:
        modified = load_json("templates/ios-device-lab-health.receipt.example.json")
        modified["target"].pop("appInstalled", None)
        json.dump(modified, missing_app_installed_receipt)
        missing_app_installed_receipt.flush()
        missing_app_installed = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                missing_app_installed_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_app_installed.returncode == 0:
        fail("iOS device-lab health receipt validation must require target.appInstalled")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_app_launched_receipt:
        modified = load_json("templates/ios-device-lab-health.receipt.example.json")
        modified["target"].pop("appLaunched", None)
        json.dump(modified, missing_app_launched_receipt)
        missing_app_launched_receipt.flush()
        missing_app_launched = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-device-lab-health-receipt",
                missing_app_launched_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_app_launched.returncode == 0:
        fail("iOS device-lab health receipt validation must require target.appLaunched")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_matrix_metadata_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["deviceTest"]["ios"].pop("matrix", None)
        json.dump(modified, missing_matrix_metadata_adapter)
        missing_matrix_metadata_adapter.flush()
        missing_matrix_metadata = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_matrix_metadata_adapter.name,
                "--mode",
                "matrix",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_matrix_metadata.returncode == 0:
        fail("physical-device matrix mode must require adapter matrix metadata before dispatch")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_visual_evidence_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["allowedEvidence"] = [
            item
            for item in modified["physicalDevice"]["allowedEvidence"]
            if item != "sterile-screenshots"
        ]
        json.dump(modified, missing_visual_evidence_adapter)
        missing_visual_evidence_adapter.flush()
        missing_visual_evidence = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_visual_evidence_adapter.name,
                "--mode",
                "visual",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_visual_evidence.returncode == 0:
        fail("physical-device visual mode must require sterile-screenshots evidence policy")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_accessibility_evidence_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["allowedEvidence"] = [
            item
            for item in modified["physicalDevice"]["allowedEvidence"]
            if item != "accessibility-assertions"
        ]
        json.dump(modified, missing_accessibility_evidence_adapter)
        missing_accessibility_evidence_adapter.flush()
        missing_accessibility_evidence = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_accessibility_evidence_adapter.name,
                "--mode",
                "accessibility",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_accessibility_evidence.returncode == 0:
        fail("physical-device accessibility mode must require accessibility-assertions evidence policy")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_wda_evidence_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["allowedEvidence"] = [
            item
            for item in modified["physicalDevice"]["allowedEvidence"]
            if item != "wda-session-assertions"
        ]
        json.dump(modified, missing_wda_evidence_adapter)
        missing_wda_evidence_adapter.flush()
        missing_wda_evidence = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_wda_evidence_adapter.name,
                "--mode",
                "wda",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_wda_evidence.returncode == 0:
        fail("physical-device WDA mode must require wda-session-assertions evidence policy")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_matrix_evidence_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["allowedEvidence"] = [
            item
            for item in modified["physicalDevice"]["allowedEvidence"]
            if item != "matrix-coverage"
        ]
        json.dump(modified, missing_matrix_evidence_adapter)
        missing_matrix_evidence_adapter.flush()
        missing_matrix_evidence = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-adapter",
                "--adapter",
                missing_matrix_evidence_adapter.name,
                "--mode",
                "matrix",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if missing_matrix_evidence.returncode == 0:
        fail("physical-device matrix mode must require matrix-coverage evidence policy")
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
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_matrix_metadata_adapter:
        modified = load_json("templates/adapter.example.json")
        modified["deviceTest"]["ios"]["matrix"]["deviceAliases"] = ["Preview iPhone"]
        json.dump(modified, bad_matrix_metadata_adapter)
        bad_matrix_metadata_adapter.flush()
        bad_matrix_metadata = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-adapter",
                bad_matrix_metadata_adapter.name,
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if bad_matrix_metadata.returncode == 0:
        fail("deviceTest matrix metadata must reject non-alias device names")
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
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-physical-device-receipt",
        "templates/ios-physical-device-visual.receipt.example.json",
        "--adapter",
        "templates/adapter.example.json",
        "--mode",
        "visual",
        "--approval-ref",
        "example-approval-001",
        "--verify-artifacts",
        "--json",
    ])
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-physical-device-receipt",
        "templates/ios-physical-device-accessibility.receipt.example.json",
        "--adapter",
        "templates/adapter.example.json",
        "--mode",
        "accessibility",
        "--approval-ref",
        "example-approval-001",
        "--verify-artifacts",
        "--json",
    ])
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-physical-device-receipt",
        "templates/ios-physical-device-wda.receipt.example.json",
        "--adapter",
        "templates/adapter.example.json",
        "--mode",
        "wda",
        "--approval-ref",
        "example-approval-001",
        "--verify-artifacts",
        "--json",
    ])
    run([
        "python3",
        "scripts/aak.py",
        "validate-ios-physical-device-receipt",
        "templates/ios-physical-device-matrix.receipt.example.json",
        "--adapter",
        "templates/adapter.example.json",
        "--mode",
        "matrix",
        "--approval-ref",
        "example-approval-001",
        "--verify-artifacts",
        "--json",
    ])
    physical_receipt = load_json("templates/ios-physical-device.receipt.example.json")
    physical_smoke_receipt = load_json("templates/ios-physical-device-smoke.receipt.example.json")
    physical_interaction_receipt = load_json("templates/ios-physical-device-interaction.receipt.example.json")
    physical_visual_receipt = load_json("templates/ios-physical-device-visual.receipt.example.json")
    physical_accessibility_receipt = load_json("templates/ios-physical-device-accessibility.receipt.example.json")
    physical_wda_receipt = load_json("templates/ios-physical-device-wda.receipt.example.json")
    physical_matrix_receipt = load_json("templates/ios-physical-device-matrix.receipt.example.json")
    if evaluate_applicable_conditionals(physical_receipt_schema, physical_receipt):
        fail("physical-device readiness fixture must satisfy readiness schema policy")
    smoke_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_smoke_receipt)
    if smoke_schema_errors:
        fail("physical-device smoke fixture must satisfy smoke schema policy: " + "; ".join(smoke_schema_errors))
    interaction_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_interaction_receipt)
    if interaction_schema_errors:
        fail("physical-device interaction fixture must satisfy interaction schema policy: " + "; ".join(interaction_schema_errors))
    visual_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_visual_receipt)
    if visual_schema_errors:
        fail("physical-device visual fixture must satisfy visual schema policy: " + "; ".join(visual_schema_errors))
    accessibility_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_accessibility_receipt)
    if accessibility_schema_errors:
        fail("physical-device accessibility fixture must satisfy accessibility schema policy: " + "; ".join(accessibility_schema_errors))
    wda_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_wda_receipt)
    if wda_schema_errors:
        fail("physical-device WDA fixture must satisfy WDA schema policy: " + "; ".join(wda_schema_errors))
    matrix_schema_errors = evaluate_applicable_conditionals(physical_receipt_schema, physical_matrix_receipt)
    if matrix_schema_errors:
        fail("physical-device matrix fixture must satisfy matrix schema policy: " + "; ".join(matrix_schema_errors))
    modified = json.loads(json.dumps(physical_visual_receipt))
    modified["matrix"] = json.loads(json.dumps(physical_matrix_receipt["matrix"]))
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject matrix blocks outside matrix mode")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as stray_matrix_receipt:
        json.dump(modified, stray_matrix_receipt)
        stray_matrix_receipt.flush()
        stray_matrix = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                stray_matrix_receipt.name,
                "--mode",
                "visual",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if stray_matrix.returncode == 0:
        fail("physical-device receipt validation must reject matrix blocks outside matrix mode")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as undercovered_matrix_receipt:
        modified = json.loads(json.dumps(physical_matrix_receipt))
        modified["matrix"]["coveredDeviceAliases"] = ["preview-primary"]
        modified["matrix"]["deviceAliasCount"] = 1
        modified["matrix"]["coveredOSVersionAliases"] = ["ios-current"]
        modified["matrix"]["osVersionAliasCount"] = 1
        json.dump(modified, undercovered_matrix_receipt)
        undercovered_matrix_receipt.flush()
        undercovered_matrix = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                undercovered_matrix_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--mode",
                "matrix",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if undercovered_matrix.returncode == 0:
        fail("physical-device matrix receipts must satisfy adapter minimum coverage")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as unapproved_matrix_receipt:
        modified = json.loads(json.dumps(physical_matrix_receipt))
        modified["matrix"]["coveredDeviceAliases"] = ["preview-primary", "unapproved-device"]
        modified["matrix"]["coveredOSVersionAliases"] = ["ios-current", "unapproved-os"]
        json.dump(modified, unapproved_matrix_receipt)
        unapproved_matrix_receipt.flush()
        unapproved_matrix = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                unapproved_matrix_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--mode",
                "matrix",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if unapproved_matrix.returncode == 0:
        fail("physical-device matrix receipts must use adapter-approved matrix aliases")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as malformed_matrix_receipt:
        modified = json.loads(json.dumps(physical_matrix_receipt))
        modified["matrix"]["coveredDeviceAliases"] = [{"bad": "alias"}]
        modified["matrix"]["deviceAliasCount"] = 1
        json.dump(modified, malformed_matrix_receipt)
        malformed_matrix_receipt.flush()
        malformed_matrix = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                malformed_matrix_receipt.name,
                "--adapter",
                "templates/adapter.example.json",
                "--mode",
                "matrix",
                "--approval-ref",
                "example-approval-001",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if malformed_matrix.returncode == 0:
        fail("physical-device matrix receipts must reject malformed alias arrays")
    try:
        malformed_matrix_payload = json.loads(malformed_matrix.stdout)
    except json.JSONDecodeError as exc:
        fail(f"physical-device matrix receipt validation must return JSON errors for malformed aliases: {exc}")
    if malformed_matrix_payload.get("ok") is not False:
        fail("physical-device matrix receipt validation must report malformed aliases without crashing")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as stray_fixture_matrix_receipt:
        modified = load_json("templates/fixture-ui-smoke.receipt.example.json")
        modified["matrix"] = json.loads(json.dumps(physical_matrix_receipt["matrix"]))
        json.dump(modified, stray_fixture_matrix_receipt)
        stray_fixture_matrix_receipt.flush()
        stray_fixture_matrix = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-fixture-ui-smoke-receipt",
                stray_fixture_matrix_receipt.name,
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if stray_fixture_matrix.returncode == 0:
        fail("fixture UI smoke receipts must reject physical-device matrix blocks")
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
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_device_test_rung:
        modified = json.loads(json.dumps(physical_receipt))
        modified["deviceTest"]["rung"] = "smoke"
        json.dump(modified, bad_device_test_rung)
        bad_device_test_rung.flush()
        device_test_rung = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_device_test_rung.name,
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if device_test_rung.returncode == 0:
        fail("physical-device receipts must reject deviceTest rung mismatches")
    modified = json.loads(json.dumps(physical_receipt))
    modified["deviceTest"]["rung"] = "smoke"
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject deviceTest rung mismatches")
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
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_visual_screenshot_policy:
        modified = json.loads(json.dumps(physical_visual_receipt))
        modified["privacy"]["screenshots"] = "none"
        json.dump(modified, bad_visual_screenshot_policy)
        bad_visual_screenshot_policy.flush()
        visual_screenshot_policy = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_visual_screenshot_policy.name,
                "--mode",
                "visual",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if visual_screenshot_policy.returncode == 0:
        fail("physical-device visual receipts must require sterile-only screenshot policy")
    modified = json.loads(json.dumps(physical_visual_receipt))
    modified["privacy"]["screenshots"] = "none"
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject visual receipts without sterile-only screenshot policy")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_visual_command:
        modified = json.loads(json.dumps(physical_visual_receipt))
        modified["commands"] = [
            command
            for command in modified["commands"]
            if command.get("class") != "ios-physical-visual"
        ]
        json.dump(modified, bad_visual_command)
        bad_visual_command.flush()
        visual_command = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_visual_command.name,
                "--mode",
                "visual",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if visual_command.returncode == 0:
        fail("physical-device visual receipts must reject succeeded receipts without a visual command")
    modified = json.loads(json.dumps(physical_visual_receipt))
    modified["commands"] = [
        command
        for command in modified["commands"]
        if command.get("class") != "ios-physical-visual"
    ]
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded visual receipts without a visual command")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_visual_events:
        modified = json.loads(json.dumps(physical_visual_receipt))
        modified["evidence"]["expectedEvents"] = [
            event
            for event in modified["evidence"]["expectedEvents"]
            if event != "approved-sterile-visual-attested"
        ]
        modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
        json.dump(modified, bad_visual_events)
        bad_visual_events.flush()
        visual_events = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_visual_events.name,
                "--mode",
                "visual",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if visual_events.returncode == 0:
        fail("physical-device visual receipts must reject succeeded receipts without an approved visual event")
    modified = json.loads(json.dumps(physical_visual_receipt))
    modified["evidence"]["expectedEvents"] = [
        event
        for event in modified["evidence"]["expectedEvents"]
        if event != "approved-sterile-visual-attested"
    ]
    modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded visual receipts without an approved visual event")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_visual_withheld:
        modified = json.loads(json.dumps(physical_visual_receipt))
        modified["evidence"]["withheld"] = [
            item
            for item in modified["evidence"]["withheld"]
            if item.get("label") != "sterile-screenshots"
        ]
        json.dump(modified, bad_visual_withheld)
        bad_visual_withheld.flush()
        visual_withheld = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_visual_withheld.name,
                "--mode",
                "visual",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if visual_withheld.returncode == 0:
        fail("physical-device visual receipts must name withheld sterile screenshot evidence")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_accessibility_raw_trees:
        modified = json.loads(json.dumps(physical_accessibility_receipt))
        modified["privacy"]["rawAccessibilityTrees"] = True
        json.dump(modified, bad_accessibility_raw_trees)
        bad_accessibility_raw_trees.flush()
        accessibility_raw_trees = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_accessibility_raw_trees.name,
                "--mode",
                "accessibility",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if accessibility_raw_trees.returncode == 0:
        fail("physical-device accessibility receipts must reject raw accessibility trees")
    modified = json.loads(json.dumps(physical_accessibility_receipt))
    modified["privacy"]["rawAccessibilityTrees"] = True
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject accessibility receipts with raw accessibility trees")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_accessibility_screenshots:
        modified = json.loads(json.dumps(physical_accessibility_receipt))
        modified["privacy"]["screenshots"] = "sterile-only"
        json.dump(modified, bad_accessibility_screenshots)
        bad_accessibility_screenshots.flush()
        accessibility_screenshots = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_accessibility_screenshots.name,
                "--mode",
                "accessibility",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if accessibility_screenshots.returncode == 0:
        fail("physical-device accessibility receipts must reject screenshots")
    modified = json.loads(json.dumps(physical_accessibility_receipt))
    modified["privacy"]["screenshots"] = "sterile-only"
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject accessibility receipts with screenshots")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_accessibility_command:
        modified = json.loads(json.dumps(physical_accessibility_receipt))
        modified["commands"] = [
            command
            for command in modified["commands"]
            if command.get("class") != "ios-physical-accessibility"
        ]
        json.dump(modified, bad_accessibility_command)
        bad_accessibility_command.flush()
        accessibility_command = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_accessibility_command.name,
                "--mode",
                "accessibility",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if accessibility_command.returncode == 0:
        fail("physical-device accessibility receipts must reject succeeded receipts without an accessibility command")
    modified = json.loads(json.dumps(physical_accessibility_receipt))
    modified["commands"] = [
        command
        for command in modified["commands"]
        if command.get("class") != "ios-physical-accessibility"
    ]
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded accessibility receipts without an accessibility command")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_accessibility_events:
        modified = json.loads(json.dumps(physical_accessibility_receipt))
        modified["evidence"]["expectedEvents"] = [
            event
            for event in modified["evidence"]["expectedEvents"]
            if event != "approved-accessibility-assertions-checked"
        ]
        modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
        json.dump(modified, bad_accessibility_events)
        bad_accessibility_events.flush()
        accessibility_events = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_accessibility_events.name,
                "--mode",
                "accessibility",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if accessibility_events.returncode == 0:
        fail("physical-device accessibility receipts must reject succeeded receipts without accessibility assertion events")
    modified = json.loads(json.dumps(physical_accessibility_receipt))
    modified["evidence"]["expectedEvents"] = [
        event
        for event in modified["evidence"]["expectedEvents"]
        if event != "approved-accessibility-assertions-checked"
    ]
    modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded accessibility receipts without accessibility assertion events")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_accessibility_withheld:
        modified = json.loads(json.dumps(physical_accessibility_receipt))
        modified["evidence"]["withheld"] = [
            item
            for item in modified["evidence"]["withheld"]
            if item.get("label") != "raw-accessibility-trees"
        ]
        json.dump(modified, bad_accessibility_withheld)
        bad_accessibility_withheld.flush()
        accessibility_withheld = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_accessibility_withheld.name,
                "--mode",
                "accessibility",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if accessibility_withheld.returncode == 0:
        fail("physical-device accessibility receipts must name withheld raw accessibility tree evidence")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_wda_attempt:
        modified = json.loads(json.dumps(physical_wda_receipt))
        modified["target"]["wdaAttempted"] = False
        json.dump(modified, bad_wda_attempt)
        bad_wda_attempt.flush()
        wda_attempt = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_wda_attempt.name,
                "--mode",
                "wda",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if wda_attempt.returncode == 0:
        fail("physical-device WDA receipts must require an explicit WDA attempt")
    modified = json.loads(json.dumps(physical_wda_receipt))
    modified["target"]["wdaAttempted"] = False
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject WDA receipts without an explicit WDA attempt")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_wda_command:
        modified = json.loads(json.dumps(physical_wda_receipt))
        modified["commands"] = [
            command
            for command in modified["commands"]
            if command.get("class") != "ios-physical-wda"
        ]
        json.dump(modified, bad_wda_command)
        bad_wda_command.flush()
        wda_command = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_wda_command.name,
                "--mode",
                "wda",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if wda_command.returncode == 0:
        fail("physical-device WDA receipts must reject succeeded receipts without a WDA command")
    modified = json.loads(json.dumps(physical_wda_receipt))
    modified["commands"] = [
        command
        for command in modified["commands"]
        if command.get("class") != "ios-physical-wda"
    ]
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded WDA receipts without a WDA command")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_wda_events:
        modified = json.loads(json.dumps(physical_wda_receipt))
        modified["evidence"]["expectedEvents"] = [
            event
            for event in modified["evidence"]["expectedEvents"]
            if event != "approved-wda-session-attested"
        ]
        modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
        json.dump(modified, bad_wda_events)
        bad_wda_events.flush()
        wda_events = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_wda_events.name,
                "--mode",
                "wda",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if wda_events.returncode == 0:
        fail("physical-device WDA receipts must reject succeeded receipts without WDA session events")
    modified = json.loads(json.dumps(physical_wda_receipt))
    modified["evidence"]["expectedEvents"] = [
        event
        for event in modified["evidence"]["expectedEvents"]
        if event != "approved-wda-session-attested"
    ]
    modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded WDA receipts without WDA session events")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_wda_withheld:
        modified = json.loads(json.dumps(physical_wda_receipt))
        modified["evidence"]["withheld"] = [
            item
            for item in modified["evidence"]["withheld"]
            if item.get("label") != "raw-wda-session"
        ]
        json.dump(modified, bad_wda_withheld)
        bad_wda_withheld.flush()
        wda_withheld = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_wda_withheld.name,
                "--mode",
                "wda",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if wda_withheld.returncode == 0:
        fail("physical-device WDA receipts must name withheld raw WDA session evidence")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_matrix_wda_attempt:
        modified = json.loads(json.dumps(physical_matrix_receipt))
        modified["target"]["wdaAttempted"] = True
        json.dump(modified, bad_matrix_wda_attempt)
        bad_matrix_wda_attempt.flush()
        matrix_wda_attempt = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_matrix_wda_attempt.name,
                "--mode",
                "matrix",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if matrix_wda_attempt.returncode == 0:
        fail("physical-device matrix receipts must reject WDA attempts")
    modified = json.loads(json.dumps(physical_matrix_receipt))
    modified["target"]["wdaAttempted"] = True
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject matrix receipts with WDA attempts")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_matrix_command:
        modified = json.loads(json.dumps(physical_matrix_receipt))
        modified["commands"] = [
            command
            for command in modified["commands"]
            if command.get("class") != "ios-physical-matrix"
        ]
        json.dump(modified, bad_matrix_command)
        bad_matrix_command.flush()
        matrix_command = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_matrix_command.name,
                "--mode",
                "matrix",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if matrix_command.returncode == 0:
        fail("physical-device matrix receipts must reject succeeded receipts without a matrix command")
    modified = json.loads(json.dumps(physical_matrix_receipt))
    modified["commands"] = [
        command
        for command in modified["commands"]
        if command.get("class") != "ios-physical-matrix"
    ]
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded matrix receipts without a matrix command")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_matrix_events:
        modified = json.loads(json.dumps(physical_matrix_receipt))
        modified["evidence"]["expectedEvents"] = [
            event
            for event in modified["evidence"]["expectedEvents"]
            if event != "approved-device-matrix-covered"
        ]
        modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
        json.dump(modified, bad_matrix_events)
        bad_matrix_events.flush()
        matrix_events = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_matrix_events.name,
                "--mode",
                "matrix",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if matrix_events.returncode == 0:
        fail("physical-device matrix receipts must reject succeeded receipts without matrix coverage events")
    modified = json.loads(json.dumps(physical_matrix_receipt))
    modified["evidence"]["expectedEvents"] = [
        event
        for event in modified["evidence"]["expectedEvents"]
        if event != "approved-device-matrix-covered"
    ]
    modified["evidence"]["observedEventCount"] = len(modified["evidence"]["expectedEvents"])
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject succeeded matrix receipts without matrix coverage events")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_matrix_withheld:
        modified = json.loads(json.dumps(physical_matrix_receipt))
        modified["evidence"]["withheld"] = [
            item
            for item in modified["evidence"]["withheld"]
            if item.get("label") != "raw-device-inventory"
        ]
        json.dump(modified, bad_matrix_withheld)
        bad_matrix_withheld.flush()
        matrix_withheld = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_matrix_withheld.name,
                "--mode",
                "matrix",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if matrix_withheld.returncode == 0:
        fail("physical-device matrix receipts must name withheld raw device inventory evidence")
    modified = json.loads(json.dumps(physical_matrix_receipt))
    modified["evidence"]["withheld"] = [
        item
        for item in modified["evidence"]["withheld"]
        if item.get("label") != "raw-device-inventory"
    ]
    if not evaluate_applicable_conditionals(physical_receipt_schema, modified):
        fail("physical-device schema policy must reject matrix receipts without withheld raw device inventory evidence")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as bad_matrix_counts:
        modified = json.loads(json.dumps(physical_matrix_receipt))
        modified["matrix"]["deviceAliasCount"] = modified["matrix"]["deviceAliasCount"] + 1
        json.dump(modified, bad_matrix_counts)
        bad_matrix_counts.flush()
        matrix_counts = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "validate-ios-physical-device-receipt",
                bad_matrix_counts.name,
                "--mode",
                "matrix",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if matrix_counts.returncode == 0:
        fail("physical-device matrix receipts must reject matrix counts that do not match alias lists")
    adopting_physical = (ROOT / "docs" / "adopting-ios-physical-device.md").read_text(encoding="utf-8")
    adapter_contract = (ROOT / "docs" / "adapter-contract.md").read_text(encoding="utf-8")
    if "interactionCommand" not in adopting_physical or "approved-app-interacted" not in adopting_physical:
        fail("iOS physical-device adoption docs must document interaction promotion")
    if "physicalDevice.interactionCommand" not in adapter_contract:
        fail("adapter contract docs must document physicalDevice.interactionCommand")
    if "visualCommand" not in adopting_physical or "approved-sterile-visual-attested" not in adopting_physical:
        fail("iOS physical-device adoption docs must document visual promotion")
    if "physicalDevice.visualCommand" not in adapter_contract:
        fail("adapter contract docs must document physicalDevice.visualCommand")
    if "accessibilityCommand" not in adopting_physical or "approved-accessibility-assertions-checked" not in adopting_physical:
        fail("iOS physical-device adoption docs must document accessibility promotion")
    if "physicalDevice.accessibilityCommand" not in adapter_contract:
        fail("adapter contract docs must document physicalDevice.accessibilityCommand")
    if "wdaCommand" not in adopting_physical or "approved-wda-session-attested" not in adopting_physical:
        fail("iOS physical-device adoption docs must document WDA promotion")
    if "physicalDevice.wdaCommand" not in adapter_contract or "wdaOptIn" not in adapter_contract:
        fail("adapter contract docs must document physicalDevice WDA opt-in")
    if "matrixCommand" not in adopting_physical or "approved-device-matrix-covered" not in adopting_physical:
        fail("iOS physical-device adoption docs must document matrix promotion")
    if (
        "physicalDevice.matrixCommand" not in adapter_contract
        or "matrix-coverage" not in adapter_contract
        or "deviceTest.ios.matrix" not in adapter_contract
    ):
        fail("adapter contract docs must document physicalDevice matrix coverage")
    if "labHealthCommand" not in adopting_physical or "ios-device-lab-health" not in adopting_physical:
        fail("iOS physical-device adoption docs must document device-lab health")
    if "physicalDevice.labHealthCommand" not in adapter_contract or "ios-device-lab-health/v1" not in adapter_contract:
        fail("adapter contract docs must document iOS device-lab health")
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
    adopter_proof = run([
        "python3",
        "scripts/aak.py",
        "prove-ios-physical-adopter",
        "--adapter",
        "templates/adapter.example.json",
        "--repo",
        ".",
        "--json",
    ])
    adopter_payload = json.loads(adopter_proof.stdout)
    if adopter_payload.get("ok") is not True:
        fail("iOS physical adopter proof must pass for the example adapter")
    if adopter_payload.get("physical_device_actions") is not False:
        fail("iOS physical adopter proof must be device-free unless --run-private is passed")
    assertions = adopter_payload.get("workflowAssertions")
    if not isinstance(assertions, dict) or not assertions or not all(assertions.values()):
        fail("iOS physical adopter proof must assert the rendered lab-health gate")
    if adopter_payload.get("renderedWorkflowCount", 0) < 1:
        fail("iOS physical adopter proof must render workflows")
    private_without_approval = subprocess.run(
        [
            "python3",
            "scripts/aak.py",
            "prove-ios-physical-adopter",
            "--adapter",
            "templates/adapter.example.json",
            "--repo",
            ".",
            "--run-private",
            "--json",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if private_without_approval.returncode == 0:
        fail("iOS physical adopter proof must require approval ref before private execution")
    workflow_gate_script = (
        "import argparse, importlib.util, pathlib, sys\n"
        "spec = importlib.util.spec_from_file_location('aak', pathlib.Path('scripts/aak.py').resolve())\n"
        "aak = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(aak)\n"
        "def fail_workflow(*_args, **_kwargs):\n"
        "    return ({'forcedWorkflowProof': False}, ['forced workflow proof failure'])\n"
        "aak.assert_ios_physical_lab_health_preflight_workflow = fail_workflow\n"
        "args = argparse.Namespace(\n"
        "    adapter='templates/adapter.example.json', repo='.', mode='readiness', output=None,\n"
        "    force=False, run_private=True, approval_ref='example-approval-001', work_dir=None,\n"
        "    command_cwd='work', json=True,\n"
        ")\n"
        "raise SystemExit(aak.command_prove_ios_physical_adopter(args))\n"
    )
    workflow_gate = subprocess.run(
        ["python3", "-c", workflow_gate_script],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if workflow_gate.returncode == 0:
        fail("iOS physical adopter proof must fail when rendered workflow proof fails")
    workflow_gate_payload = json.loads(workflow_gate.stdout)
    if workflow_gate_payload.get("physical_device_actions") is not False:
        fail("iOS physical adopter proof must not take private actions after workflow proof failure")
    if workflow_gate_payload.get("commands"):
        fail("iOS physical adopter proof must not run private commands after workflow proof failure")
    if workflow_gate_payload.get("privateRun", {}).get("failedStep") != "workflow-proof":
        fail("iOS physical adopter proof must report workflow-proof before private execution")
    with tempfile.TemporaryDirectory(prefix="aak-adopter-stale-") as stale_dir:
        stale_root = Path(stale_dir)
        noop_command = stale_root / "noop.py"
        noop_command.write_text("raise SystemExit(0)\n", encoding="utf-8")
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["labHealthCommand"] = f"python3 {noop_command}"
        modified["physicalDevice"]["readinessCommand"] = f"python3 {noop_command}"
        modified["physicalDevice"]["receiptPath"] = "artifacts/ios-physical-device/ios-physical-device.receipt.json"
        modified["physicalDevice"]["labHealthReceiptPath"] = "artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json"
        modified["physicalDevice"]["privateEnv"] = {}
        stale_adapter = stale_root / "adapter.json"
        stale_adapter.write_text(json.dumps(modified), encoding="utf-8")
        lab_receipt_path = stale_root / modified["physicalDevice"]["labHealthReceiptPath"]
        lab_receipt_path.parent.mkdir(parents=True, exist_ok=True)
        lab_receipt = load_json("templates/ios-device-lab-health.receipt.example.json")
        lab_receipt["approval"]["approvalRef"] = "example-approval-001"
        lab_receipt_path.write_text(json.dumps(lab_receipt), encoding="utf-8")
        physical_receipt_path = stale_root / modified["physicalDevice"]["receiptPath"]
        physical_receipt_path.parent.mkdir(parents=True, exist_ok=True)
        artifact_path = stale_root / "artifacts/ios-physical-device/readiness.log"
        artifact_path.write_text("stale physical readiness artifact\n", encoding="utf-8")
        physical_receipt = load_json("templates/ios-physical-device.receipt.example.json")
        physical_receipt["approval"]["approvalRef"] = "example-approval-001"
        physical_receipt["evidence"]["artifacts"][0]["path"] = "artifacts/ios-physical-device/readiness.log"
        physical_receipt["evidence"]["artifacts"][0]["sha256"] = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
        physical_receipt["evidence"]["artifacts"][0]["sizeBytes"] = artifact_path.stat().st_size
        physical_receipt_path.write_text(json.dumps(physical_receipt), encoding="utf-8")
        stale_proof = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "prove-ios-physical-adopter",
                "--adapter",
                str(stale_adapter),
                "--repo",
                ".",
                "--run-private",
                "--approval-ref",
                "example-approval-001",
                "--work-dir",
                str(stale_root),
                "--command-cwd",
                "work",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if stale_proof.returncode == 0:
        fail("iOS physical adopter proof must not validate stale receipts when private commands do not write fresh receipts")
    stale_payload = json.loads(stale_proof.stdout)
    if stale_payload.get("privateRun", {}).get("failedStep") != "validate-lab-receipt":
        fail("iOS physical adopter proof stale receipt regression should fail at lab receipt validation")
    with tempfile.TemporaryDirectory(prefix="aak-adopter-failed-lab-") as failed_lab_dir:
        failed_lab_root = Path(failed_lab_dir)
        failed_lab_receipt = load_json("templates/ios-device-lab-health.receipt.example.json")
        failed_lab_receipt["result"] = "failed"
        failed_lab_receipt["approval"]["approvalRef"] = "example-approval-001"
        failed_lab_receipt["commands"][0]["exitCode"] = 1
        failed_lab_receipt["commands"][0]["result"] = "failed"
        failed_lab_command = failed_lab_root / "failed_lab.py"
        failed_lab_command.write_text(
            "import json\n"
            "from pathlib import Path\n"
            f"receipt = json.loads({json.dumps(json.dumps(failed_lab_receipt))})\n"
            "path = Path('artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json')\n"
            "path.parent.mkdir(parents=True, exist_ok=True)\n"
            "path.write_text(json.dumps(receipt), encoding='utf-8')\n"
            "raise SystemExit(1)\n",
            encoding="utf-8",
        )
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["labHealthCommand"] = f"python3 {failed_lab_command}"
        modified["physicalDevice"]["readinessCommand"] = f"python3 {noop_command}"
        modified["physicalDevice"]["privateEnv"] = {}
        failed_lab_adapter = failed_lab_root / "adapter.json"
        failed_lab_adapter.write_text(json.dumps(modified), encoding="utf-8")
        failed_lab_proof = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "prove-ios-physical-adopter",
                "--adapter",
                str(failed_lab_adapter),
                "--repo",
                ".",
                "--run-private",
                "--approval-ref",
                "example-approval-001",
                "--work-dir",
                str(failed_lab_root),
                "--command-cwd",
                "work",
                "--json",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
    if failed_lab_proof.returncode == 0:
        fail("iOS physical adopter proof must fail when lab command writes a failed receipt")
    failed_lab_payload = json.loads(failed_lab_proof.stdout)
    failed_lab_commands = {item.get("name"): item.get("exitCode") for item in failed_lab_payload.get("commands", [])}
    if failed_lab_commands.get("run-lab") != 1 or failed_lab_commands.get("validate-lab-receipt") != 0:
        fail("iOS physical adopter proof must validate lab receipts after failed lab commands")
    if failed_lab_payload.get("privateRun", {}).get("failedStep") != "assert-lab-succeeded":
        fail("iOS physical adopter proof failed lab receipt should fail at lab success assertion")
    with tempfile.TemporaryDirectory(prefix="aak-adopter-failed-physical-") as failed_physical_dir:
        failed_physical_root = Path(failed_physical_dir)
        lab_success_receipt = load_json("templates/ios-device-lab-health.receipt.example.json")
        lab_success_receipt["approval"]["approvalRef"] = "example-approval-001"
        lab_success_command = failed_physical_root / "lab_success.py"
        lab_success_command.write_text(
            "import json, os\n"
            "from pathlib import Path\n"
            "if os.environ.get('LOCAL_PRIVATE_PROOF') != 'expected':\n"
            "    raise SystemExit(81)\n"
            f"receipt = json.loads({json.dumps(json.dumps(lab_success_receipt))})\n"
            "path = Path('artifacts/ios-device-lab-health/ios-device-lab-health.receipt.json')\n"
            "path.parent.mkdir(parents=True, exist_ok=True)\n"
            "path.write_text(json.dumps(receipt), encoding='utf-8')\n",
            encoding="utf-8",
        )
        physical_artifact_text = "failed physical readiness artifact\n"
        failed_physical_receipt = load_json("templates/ios-physical-device.receipt.example.json")
        failed_physical_receipt["result"] = "failed"
        failed_physical_receipt["approval"]["approvalRef"] = "example-approval-001"
        failed_physical_receipt["commands"][0]["exitCode"] = 1
        failed_physical_receipt["commands"][0]["result"] = "failed"
        failed_physical_receipt["evidence"]["artifacts"][0]["path"] = "artifacts/ios-physical-device/readiness.log"
        failed_physical_receipt["evidence"]["artifacts"][0]["sha256"] = hashlib.sha256(
            physical_artifact_text.encode("utf-8")
        ).hexdigest()
        failed_physical_receipt["evidence"]["artifacts"][0]["sizeBytes"] = len(physical_artifact_text.encode("utf-8"))
        failed_physical_command = failed_physical_root / "failed_physical.py"
        failed_physical_command.write_text(
            "import json, os\n"
            "from pathlib import Path\n"
            "if os.environ.get('LOCAL_PRIVATE_PROOF') != 'expected':\n"
            "    raise SystemExit(82)\n"
            f"receipt = json.loads({json.dumps(json.dumps(failed_physical_receipt))})\n"
            f"artifact_text = {physical_artifact_text!r}\n"
            "artifact = Path('artifacts/ios-physical-device/readiness.log')\n"
            "artifact.parent.mkdir(parents=True, exist_ok=True)\n"
            "artifact.write_text(artifact_text, encoding='utf-8')\n"
            "path = Path('artifacts/ios-physical-device/ios-physical-device.receipt.json')\n"
            "path.write_text(json.dumps(receipt), encoding='utf-8')\n"
            "raise SystemExit(1)\n",
            encoding="utf-8",
        )
        modified = load_json("templates/adapter.example.json")
        modified["physicalDevice"]["labHealthCommand"] = f"python3 {lab_success_command}"
        modified["physicalDevice"]["readinessCommand"] = f"python3 {failed_physical_command}"
        modified["physicalDevice"]["privateEnv"] = {
            "LOCAL_PRIVATE_PROOF": "${{ secrets.LOCAL_PRIVATE_PROOF_VALUE }}"
        }
        failed_physical_adapter = failed_physical_root / "adapter.json"
        failed_physical_adapter.write_text(json.dumps(modified), encoding="utf-8")
        failed_physical_env = os.environ.copy()
        failed_physical_env["LOCAL_PRIVATE_PROOF_VALUE"] = "expected"
        failed_physical_proof = subprocess.run(
            [
                "python3",
                "scripts/aak.py",
                "prove-ios-physical-adopter",
                "--adapter",
                str(failed_physical_adapter),
                "--repo",
                ".",
                "--run-private",
                "--approval-ref",
                "example-approval-001",
                "--work-dir",
                str(failed_physical_root),
                "--command-cwd",
                "work",
                "--json",
            ],
            cwd=ROOT,
            env=failed_physical_env,
            check=False,
            capture_output=True,
            text=True,
        )
    if failed_physical_proof.returncode == 0:
        fail("iOS physical adopter proof must fail when physical command writes a failed receipt")
    failed_physical_payload = json.loads(failed_physical_proof.stdout)
    failed_physical_commands = {
        item.get("name"): item.get("exitCode") for item in failed_physical_payload.get("commands", [])
    }
    if failed_physical_commands.get("run-lab") != 0 or failed_physical_commands.get("run-physical") != 1:
        fail("iOS physical adopter proof must pass adapter private env to local private commands")
    if failed_physical_commands.get("validate-physical-receipt") != 0:
        fail("iOS physical adopter proof must validate physical receipts after failed physical commands")
    if failed_physical_payload.get("privateRun", {}).get("failedStep") != "assert-physical-succeeded":
        fail("iOS physical adopter proof failed physical receipt should fail at physical success assertion")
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
        if "require_lab_health" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must expose lab-health preflight gating")
        for required_text in (
            "validate-ios-device-lab-health-adapter",
            "prepare-ios-device-lab-health",
            "validate-ios-device-lab-health-receipt",
            "Require iOS device-lab health success",
            "iOS device-lab health receipt result must be succeeded before physical-device command preparation",
        ):
            if required_text not in ios_physical_workflow_text:
                fail(f"iOS physical-device workflow must contain lab-health preflight text: {required_text}")
        if "options: [readiness, smoke, interaction, visual, accessibility, wda, matrix]" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must expose executable matrix dispatch mode")
        if "ref: main" in ios_physical_workflow_text:
            fail("iOS physical-device workflow must not checkout mutable Apple Agent Kit main")
        if "ref: 0123456789abcdef0123456789abcdef01234567" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must render a pinned Apple Agent Kit ref")
        reset_lab_index = ios_physical_workflow_text.find("Reset iOS device-lab health receipt")
        xcode_index = ios_physical_workflow_text.find("Xcode readiness")
        run_lab_index = ios_physical_workflow_text.find("Run iOS device-lab health command")
        validate_lab_index = ios_physical_workflow_text.find("Validate iOS device-lab health receipt")
        require_lab_success_index = ios_physical_workflow_text.find("Require iOS device-lab health success")
        if (
            reset_lab_index < 0
            or xcode_index < 0
            or run_lab_index < 0
            or validate_lab_index < 0
            or require_lab_success_index < 0
            or not (reset_lab_index < xcode_index < run_lab_index < validate_lab_index < require_lab_success_index)
        ):
            fail("iOS physical-device workflow must reset and validate lab-health before physical preparation")
        validate_physical_adapter_index = ios_physical_workflow_text.find("Validate iOS physical-device adapter")
        validate_lab_adapter_index = ios_physical_workflow_text.find("Validate iOS device-lab health adapter")
        prepare_lab_index = ios_physical_workflow_text.find("Prepare iOS device-lab health command")
        prepare_physical_index = ios_physical_workflow_text.find("Prepare iOS physical-device command")
        if (
            validate_physical_adapter_index < 0
            or prepare_physical_index < 0
            or validate_physical_adapter_index > prepare_physical_index
        ):
            fail("iOS physical-device workflow must validate the adapter contract before preparing the command")
        if (
            validate_lab_adapter_index < 0
            or prepare_lab_index < 0
            or not (validate_physical_adapter_index < validate_lab_adapter_index < prepare_lab_index < prepare_physical_index)
        ):
            fail("iOS physical-device workflow must validate and prepare lab-health before physical command preparation")
        if require_lab_success_index > prepare_physical_index:
            fail("iOS physical-device workflow must require lab-health success before preparing the physical command")
        if "approval_ref" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must require a private approval reference")
        if "--approval-ref \"$AAK_DISPATCH_APPROVAL_REF\"" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must bind receipt validation to dispatch approval reference")
        if ios_physical_workflow_text.count("--approval-ref \"$AAK_DISPATCH_APPROVAL_REF\"") < 3:
            fail("iOS physical-device workflow must use the same approval reference for lab-health and physical-device steps")
        if "--mode \"$AAK_DISPATCH_MODE\"" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must bind receipt validation to dispatch mode")
        if "EXAMPLE_SIGNING_TEAM: ${{ secrets.EXAMPLE_SIGNING_TEAM }}" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must render adapter-declared private env on private command steps")
        run_physical_index = ios_physical_workflow_text.find("Run iOS physical-device command")
        validate_receipt_index = ios_physical_workflow_text.find("Validate iOS physical-device receipt")
        physical_reset_index = ios_physical_workflow_text.find("Reset iOS physical-device receipt")
        if physical_reset_index < 0 or run_physical_index < 0 or not (prepare_physical_index < physical_reset_index < run_physical_index):
            fail("iOS physical-device workflow must reset the physical receipt after physical command preparation and before running it")
        private_env_needle = "EXAMPLE_SIGNING_TEAM: ${{ secrets.EXAMPLE_SIGNING_TEAM }}"
        rendered_private_env_indexes = [
            match.start()
            for match in re.finditer(re.escape(private_env_needle), ios_physical_workflow_text)
        ]
        if len(rendered_private_env_indexes) != 2:
            fail("iOS physical-device workflow must render private env on lab-health and physical command steps only")
        lab_env_scoped = any(run_lab_index < index < validate_lab_index for index in rendered_private_env_indexes)
        physical_env_scoped = any(run_physical_index < index < validate_receipt_index for index in rendered_private_env_indexes)
        if (
            not lab_env_scoped
            or not physical_env_scoped
            or any(
                not (run_lab_index < index < validate_lab_index or run_physical_index < index < validate_receipt_index)
                for index in rendered_private_env_indexes
            )
        ):
            fail("iOS physical-device private env must be scoped to lab-health and physical command steps")
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as readiness_only_adapter:
            modified = load_json("templates/adapter.example.json")
            modified["deviceTest"]["ios"]["ladder"] = [
                rung
                for rung in modified["deviceTest"]["ios"]["ladder"]
                if rung["id"] == "readiness"
            ]
            json.dump(modified, readiness_only_adapter)
            readiness_only_adapter.flush()
            readiness_output = Path(output) / "readiness-only"
            run([
                "python3",
                "scripts/aak.py",
                "render-workflows",
                "--adapter",
                readiness_only_adapter.name,
                "--output",
                str(readiness_output),
                "--force",
            ])
        readiness_only_workflow_text = (readiness_output / "ios-physical-device.yml").read_text(encoding="utf-8")
        if "options: [readiness]" not in readiness_only_workflow_text:
            fail("iOS physical-device workflow must expose only executable deviceTest rungs")
        if "default: readiness" not in readiness_only_workflow_text:
            fail("iOS physical-device workflow must keep readiness as default when readiness is the only mode")
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as smoke_only_adapter:
            modified = load_json("templates/adapter.example.json")
            modified["deviceTest"]["ios"]["ladder"] = [
                rung
                for rung in modified["deviceTest"]["ios"]["ladder"]
                if rung["id"] == "smoke"
            ]
            json.dump(modified, smoke_only_adapter)
            smoke_only_adapter.flush()
            smoke_only_output = Path(output) / "smoke-only"
            run([
                "python3",
                "scripts/aak.py",
                "render-workflows",
                "--adapter",
                smoke_only_adapter.name,
                "--output",
                str(smoke_only_output),
                "--force",
            ])
        smoke_only_workflow_text = (smoke_only_output / "ios-physical-device.yml").read_text(encoding="utf-8")
        if "options: [smoke]" not in smoke_only_workflow_text:
            fail("iOS physical-device workflow must expose a smoke-only executable ladder")
        if "default: smoke" not in smoke_only_workflow_text:
            fail("iOS physical-device workflow default must match the first rendered dispatch mode")
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json") as missing_smoke_command_adapter:
            modified = load_json("templates/adapter.example.json")
            modified["physicalDevice"].pop("smokeCommand", None)
            modified["deviceTest"]["ios"]["ladder"] = [
                rung
                for rung in modified["deviceTest"]["ios"]["ladder"]
                if rung["id"] in {"readiness", "smoke"}
            ]
            json.dump(modified, missing_smoke_command_adapter)
            missing_smoke_command_adapter.flush()
            missing_smoke_output = Path(output) / "missing-smoke-command"
            missing_smoke_render = subprocess.run(
                [
                    "python3",
                    "scripts/aak.py",
                    "render-workflows",
                    "--adapter",
                    missing_smoke_command_adapter.name,
                    "--output",
                    str(missing_smoke_output),
                    "--force",
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
        if missing_smoke_render.returncode == 0:
            fail("iOS physical-device workflow rendering must reject executable rungs without commands")
        if '--approval "${{ github.event.inputs.approval }}"' in ios_physical_workflow_text:
            fail("iOS physical-device workflow must not interpolate approval directly into shell commands")
        if '--approval-ref "${{ github.event.inputs.approval_ref }}"' in ios_physical_workflow_text:
            fail("iOS physical-device workflow must not interpolate approval_ref directly into shell commands")
        if '--mode "${{ github.event.inputs.mode }}"' in ios_physical_workflow_text:
            fail("iOS physical-device workflow must not interpolate mode directly into shell commands")
        if "steps.validate-physical-receipt.outcome == 'success'" not in ios_physical_workflow_text:
            fail("iOS physical-device workflow must gate receipt and evidence uploads on receipt validation")
        lab_health_workflow = Path(output) / "ios-device-lab-health.yml"
        if not lab_health_workflow.is_file():
            fail("iOS device-lab health workflow was not rendered")
        lab_health_workflow_text = lab_health_workflow.read_text(encoding="utf-8")
        for required_text in (
            "validate-ios-device-lab-health-adapter",
            "prepare-ios-device-lab-health",
            "validate-ios-device-lab-health-receipt",
            "ios-device-lab-health",
        ):
            if required_text not in lab_health_workflow_text:
                fail(f"iOS device-lab health workflow must contain {required_text}")
        if "ref: 0123456789abcdef0123456789abcdef01234567" not in lab_health_workflow_text:
            fail("iOS device-lab health workflow must render a pinned Apple Agent Kit ref")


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
