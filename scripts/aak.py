#!/usr/bin/env python3
"""Apple Agent Kit v0 dry-run command surface."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ROOT / "templates" / "github-actions"
SECRET_KEY_RE = re.compile(r"(token|secret|password|api[_-]?key|private[_-]?key)", re.I)
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
GITHUB_ENV_EXPRESSION_RE = re.compile(r"^\s*\${{\s*(?:secrets|vars)\.([A-Z_][A-Z0-9_]*)\s*}}\s*$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
CODEX_CAPABILITIES = {"computer-use", "browser-use"}
REPO_FULL_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
RFC3339_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
IOS_DEVICE_TEST_RUNGS = ("readiness", "smoke", "interaction", "visual", "accessibility", "wda", "matrix")
IOS_PHYSICAL_DEVICE_MODES = ("readiness", "smoke", "interaction", "visual", "accessibility", "wda", "matrix")
IOS_DEVICE_TEST_EXECUTABLE_RUNGS = set(IOS_PHYSICAL_DEVICE_MODES)
IOS_DEVICE_TEST_FUTURE_RUNGS = set(IOS_DEVICE_TEST_RUNGS) - IOS_DEVICE_TEST_EXECUTABLE_RUNGS
FORBIDDEN_CONTRACT_TEXT = [
    re.compile("BEGIN " + r"(RSA |OPENSSH |EC |DSA )?" + "PRIVATE " + "KEY"),
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{20,}"),
    re.compile(re.escape("/Users/")),
]
FORBIDDEN_RECEIPT_KEYS = {
    "deviceUdid",
    "hostName",
    "hostname",
    "localPath",
    "rawLog",
    "rawLogs",
    "serialNumber",
    "stderr",
    "stdout",
    "udid",
}
ALLOWED_SECRET_POLICY_KEYS = {"redactSecrets"}
IGNORED_DIRS = {
    ".git",
    ".goalbuddy-board",
    ".swiftpm",
    "__pycache__",
    "DerivedData",
    "build",
    "node_modules",
    "artifacts",
}


def eprint(message: str) -> None:
    print(message, file=sys.stderr)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def emit_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def load_json_file(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, [f"adapter file not found: {path}"]
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON: {exc}"]
    except OSError as exc:
        return None, [f"could not read {path}: {exc}"]
    if not isinstance(value, dict):
        return None, ["adapter root must be an object"]
    return value, []


def sanitize_adapter_file_errors(errors: list[str]) -> list[str]:
    sanitized: list[str] = []
    for error in errors:
        if error.startswith("adapter file not found:"):
            sanitized.append("adapter file not found")
        elif error.startswith("could not read "):
            sanitized.append("adapter file could not be read")
        else:
            sanitized.append(error)
    return sanitized


def validate_adapter_data(adapter: dict[str, Any]) -> list[str]:
    errors: list[str] = []

    if not adapter.get("name"):
        errors.append("adapter.name is required")

    platforms = adapter.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        errors.append("adapter.platforms must define at least one platform")
    else:
        for platform_name, config in platforms.items():
            if platform_name not in {"macos", "ios"}:
                errors.append(f"unsupported platform: {platform_name}")
                continue
            if not isinstance(config, dict):
                errors.append(f"platform config must be an object: {platform_name}")
                continue
            for key in ("project", "scheme"):
                if not config.get(key):
                    errors.append(f"platforms.{platform_name}.{key} is required")
            simulator_destination = config.get("simulatorDestination")
            if simulator_destination is not None and (not isinstance(simulator_destination, str) or not simulator_destination):
                errors.append(f"platforms.{platform_name}.simulatorDestination must be a non-empty string when present")

    privacy = adapter.get("privacy")
    if not isinstance(privacy, dict):
        errors.append("adapter.privacy is required")
    elif "redactSecrets" not in privacy:
        errors.append("adapter.privacy.redactSecrets is required")

    automation = adapter.get("automation")
    if automation is not None:
        if not isinstance(automation, dict):
            errors.append("adapter.automation must be an object when present")
        else:
            allowed = {
                "fixtureBundleIdentifier",
                "fixtureSmokeCommand",
                "logSubsystem",
                "allowedEvidence",
                "fixtureReceiptPath",
                "allowedArtifactGlobs",
            }
            for key in sorted(set(automation) - allowed):
                errors.append(f"adapter.automation.{key} is not allowed")
            for key in ("fixtureBundleIdentifier", "fixtureSmokeCommand", "logSubsystem", "fixtureReceiptPath"):
                value = automation.get(key)
                if value is not None and (not isinstance(value, str) or not value):
                    errors.append(f"adapter.automation.{key} must be a non-empty string when present")
            for key in ("allowedEvidence", "allowedArtifactGlobs"):
                value = automation.get(key)
                if value is not None:
                    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
                        errors.append(f"adapter.automation.{key} must be a list of non-empty strings")

    physical_device = adapter.get("physicalDevice")
    if physical_device is not None:
        if not isinstance(physical_device, dict):
            errors.append("adapter.physicalDevice must be an object when present")
        else:
            allowed = {
                "deviceAlias",
                "readinessCommand",
                "smokeCommand",
                "interactionCommand",
                "visualCommand",
                "accessibilityCommand",
                "wdaCommand",
                "matrixCommand",
                "labHealthCommand",
                "labHealthReceiptPath",
                "wdaOptIn",
                "receiptPath",
                "allowedEvidence",
                "allowedArtifactGlobs",
                "privateEnv",
            }
            for key in sorted(set(physical_device) - allowed):
                errors.append(f"adapter.physicalDevice.{key} is not allowed")
            for key in (
                "deviceAlias",
                "readinessCommand",
                "smokeCommand",
                "interactionCommand",
                "visualCommand",
                "accessibilityCommand",
                "wdaCommand",
                "matrixCommand",
                "labHealthCommand",
                "labHealthReceiptPath",
                "receiptPath",
            ):
                value = physical_device.get(key)
                if value is not None and (not isinstance(value, str) or not value):
                    errors.append(f"adapter.physicalDevice.{key} must be a non-empty string when present")
            wda_opt_in = physical_device.get("wdaOptIn")
            if wda_opt_in is not None and not isinstance(wda_opt_in, bool):
                errors.append("adapter.physicalDevice.wdaOptIn must be a boolean when present")
            for key in ("allowedEvidence", "allowedArtifactGlobs"):
                value = physical_device.get(key)
                if value is not None:
                    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
                        errors.append(f"adapter.physicalDevice.{key} must be a list of non-empty strings")
            private_env = physical_device.get("privateEnv")
            if private_env is not None:
                validate_private_env(private_env, errors, "adapter.physicalDevice.privateEnv")

    ci = adapter.get("ci")
    if ci is not None:
        if not isinstance(ci, dict):
            errors.append("adapter.ci must be an object when present")
        else:
            kit_ref = ci.get("appleAgentKitRef")
            if kit_ref is not None and (not isinstance(kit_ref, str) or not SHA_RE.fullmatch(kit_ref)):
                errors.append("adapter.ci.appleAgentKitRef must be a 40-character commit SHA when present")
    if physical_device is not None:
        ci_values = ci if isinstance(ci, dict) else {}
        if not isinstance(ci_values.get("appleAgentKitRef"), str) or not SHA_RE.fullmatch(ci_values.get("appleAgentKitRef", "")):
            errors.append("adapter.ci.appleAgentKitRef is required when adapter.physicalDevice is configured")

    validate_device_test(adapter, errors)

    return errors


def require_object(parent: dict[str, Any], key: str, errors: list[str], path: str) -> dict[str, Any]:
    value = parent.get(key)
    if not isinstance(value, dict):
        errors.append(f"{path}.{key} must be an object")
        return {}
    return value


def require_string(parent: dict[str, Any], key: str, errors: list[str], path: str, *, allow_empty: bool = False) -> str:
    value = parent.get(key)
    if not isinstance(value, str) or (not allow_empty and not value):
        errors.append(f"{path}.{key} must be a non-empty string")
        return ""
    return value


def require_bool(parent: dict[str, Any], key: str, errors: list[str], path: str) -> bool:
    value = parent.get(key)
    if not isinstance(value, bool):
        errors.append(f"{path}.{key} must be a boolean")
        return False
    return value


def reject_unsafe_relative_path(value: str, label: str, errors: list[str]) -> None:
    path = Path(value)
    if path.is_absolute() or value.startswith("~") or ".." in path.parts:
        errors.append(f"{label} must be a relative sanitized path or glob")
    if has_control_char(value):
        errors.append(f"{label} must not contain control characters")


def has_control_char(value: str) -> bool:
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


def validate_private_env(value: Any, errors: list[str], path: str) -> dict[str, str]:
    if not isinstance(value, dict):
        errors.append(f"{path} must be an object of environment variable names to string values")
        return {}

    private_env: dict[str, str] = {}
    for key, env_value in value.items():
        if not isinstance(key, str) or not ENV_NAME_RE.fullmatch(key):
            errors.append(f"{path} keys must be sanitized environment variable names")
            continue
        if key.startswith("AAK_"):
            errors.append(f"{path}.{key} must not use the reserved AAK_ prefix")
        if not isinstance(env_value, str) or not env_value:
            errors.append(f"{path}.{key} must be a non-empty string")
            continue
        if has_control_char(env_value):
            errors.append(f"{path}.{key} must not contain control characters")
            continue
        private_env[key] = env_value
    return private_env


def render_shell_env_exports(private_env: dict[str, str]) -> list[str]:
    lines: list[str] = []
    for key in sorted(private_env):
        lines.extend([
            f"if [ -z \"${{{key}+x}}\" ]; then",
            f"  export {key}={shlex.quote(private_env[key])}",
            "else",
            f"  export {key}",
            "fi",
        ])
    return lines


def validate_device_test(adapter: dict[str, Any], errors: list[str]) -> None:
    device_test = adapter.get("deviceTest")
    if device_test is None:
        return
    if not isinstance(device_test, dict):
        errors.append("adapter.deviceTest must be an object when present")
        return

    reject_unknown_keys(device_test, {"ios"}, errors, "adapter.deviceTest")
    ios = device_test.get("ios")
    if ios is None:
        return
    if not isinstance(ios, dict):
        errors.append("adapter.deviceTest.ios must be an object when present")
        return

    reject_unknown_keys(ios, {"ladder", "matrix"}, errors, "adapter.deviceTest.ios")
    validate_device_test_matrix(ios.get("matrix"), errors)
    ladder = ios.get("ladder")
    if ladder is None:
        return
    if not isinstance(ladder, list) or not ladder:
        errors.append("adapter.deviceTest.ios.ladder must be a non-empty list when present")
        return

    seen: set[str] = set()
    command_field_by_rung = {
        "readiness": "readinessCommand",
        "smoke": "smokeCommand",
        "interaction": "interactionCommand",
        "visual": "visualCommand",
        "accessibility": "accessibilityCommand",
        "wda": "wdaCommand",
        "matrix": "matrixCommand",
    }
    for index, rung in enumerate(ladder):
        path = f"adapter.deviceTest.ios.ladder[{index}]"
        if not isinstance(rung, dict):
            errors.append(f"{path} must be an object")
            continue

        reject_unknown_keys(rung, {"id", "status", "backend", "mode", "policy"}, errors, path)
        rung_id = require_string(rung, "id", errors, path)
        status = require_string(rung, "status", errors, path)
        backend = rung.get("backend")
        mode = rung.get("mode")
        policy = rung.get("policy")

        if rung_id and rung_id not in IOS_DEVICE_TEST_RUNGS:
            errors.append(f"{path}.id must be one of {', '.join(IOS_DEVICE_TEST_RUNGS)}")
        if rung_id in seen:
            errors.append(f"{path}.id duplicates an earlier device-test rung")
        if rung_id:
            seen.add(rung_id)

        if status and status not in {"executable", "planned", "blocked"}:
            errors.append(f"{path}.status must be executable, planned, or blocked")
        if backend is not None and (not isinstance(backend, str) or not backend):
            errors.append(f"{path}.backend must be a non-empty string when present")
        if mode is not None and (not isinstance(mode, str) or not mode):
            errors.append(f"{path}.mode must be a non-empty string when present")
        if policy is not None and (not isinstance(policy, str) or not policy):
            errors.append(f"{path}.policy must be a non-empty string when present")

        if status == "executable":
            if rung_id not in IOS_DEVICE_TEST_EXECUTABLE_RUNGS:
                errors.append(f"{path}.status must not be executable until the {rung_id} rung has a public runner policy")
            if backend != "physicalDevice":
                errors.append(f"{path}.backend must be physicalDevice for executable iOS device-test rungs")
            if mode != rung_id:
                errors.append(f"{path}.mode must match id for executable iOS device-test rungs")
            command_field = command_field_by_rung.get(rung_id)
            physical = adapter.get("physicalDevice") if isinstance(adapter.get("physicalDevice"), dict) else {}
            if command_field and (not isinstance(physical.get(command_field), str) or not physical.get(command_field)):
                errors.append(f"{path}.id {rung_id} requires adapter.physicalDevice.{command_field}")
            if rung_id == "visual":
                physical = adapter.get("physicalDevice") if isinstance(adapter.get("physicalDevice"), dict) else {}
                privacy = adapter.get("privacy") if isinstance(adapter.get("privacy"), dict) else {}
                allowed_evidence = physical.get("allowedEvidence") if isinstance(physical, dict) else []
                if privacy.get("screenshots") != "sterile-only":
                    errors.append(f"{path}.id visual requires adapter.privacy.screenshots to be sterile-only")
                if not isinstance(allowed_evidence, list) or "sterile-screenshots" not in allowed_evidence:
                    errors.append(f"{path}.id visual requires adapter.physicalDevice.allowedEvidence to include sterile-screenshots")
            if rung_id == "accessibility":
                physical = adapter.get("physicalDevice") if isinstance(adapter.get("physicalDevice"), dict) else {}
                privacy = adapter.get("privacy") if isinstance(adapter.get("privacy"), dict) else {}
                allowed_evidence = physical.get("allowedEvidence") if isinstance(physical, dict) else []
                if privacy.get("rawAccessibilityTrees") is not False:
                    errors.append(f"{path}.id accessibility requires adapter.privacy.rawAccessibilityTrees to be false")
                if not isinstance(allowed_evidence, list) or "accessibility-assertions" not in allowed_evidence:
                    errors.append(f"{path}.id accessibility requires adapter.physicalDevice.allowedEvidence to include accessibility-assertions")
            if rung_id == "wda":
                physical = adapter.get("physicalDevice") if isinstance(adapter.get("physicalDevice"), dict) else {}
                privacy = adapter.get("privacy") if isinstance(adapter.get("privacy"), dict) else {}
                allowed_evidence = physical.get("allowedEvidence") if isinstance(physical, dict) else []
                if physical.get("wdaOptIn") is not True:
                    errors.append(f"{path}.id wda requires adapter.physicalDevice.wdaOptIn to be true")
                if privacy.get("rawAccessibilityTrees") is not False:
                    errors.append(f"{path}.id wda requires adapter.privacy.rawAccessibilityTrees to be false")
                if not isinstance(allowed_evidence, list) or "wda-session-assertions" not in allowed_evidence:
                    errors.append(f"{path}.id wda requires adapter.physicalDevice.allowedEvidence to include wda-session-assertions")
            if rung_id == "matrix":
                physical = adapter.get("physicalDevice") if isinstance(adapter.get("physicalDevice"), dict) else {}
                allowed_evidence = physical.get("allowedEvidence") if isinstance(physical, dict) else []
                matrix = ios.get("matrix")
                if not isinstance(allowed_evidence, list) or "matrix-coverage" not in allowed_evidence:
                    errors.append(f"{path}.id matrix requires adapter.physicalDevice.allowedEvidence to include matrix-coverage")
                if not isinstance(matrix, dict):
                    errors.append(f"{path}.id matrix requires adapter.deviceTest.ios.matrix")
        elif rung_id in IOS_DEVICE_TEST_FUTURE_RUNGS and mode is not None:
            errors.append(f"{path}.mode must be omitted until the {rung_id} rung is executable")


def validate_safe_id_list(value: Any, errors: list[str], path: str) -> list[str]:
    if not isinstance(value, list) or not value:
        errors.append(f"{path} must be a non-empty list of sanitized aliases")
        return []
    aliases: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not isinstance(item, str) or not item:
            errors.append(f"{item_path} must be a non-empty string")
            continue
        if not SAFE_ID_RE.fullmatch(item):
            errors.append(f"{item_path} must be a sanitized alias")
            continue
        if item in seen:
            errors.append(f"{item_path} duplicates an earlier alias")
            continue
        seen.add(item)
        aliases.append(item)
    return aliases


def validate_positive_int(value: Any, errors: list[str], path: str) -> int:
    if not is_integer(value) or value < 1:
        errors.append(f"{path} must be a positive integer")
        return 0
    return int(value)


def validate_device_test_matrix(matrix: Any, errors: list[str]) -> None:
    if matrix is None:
        return
    if not isinstance(matrix, dict):
        errors.append("adapter.deviceTest.ios.matrix must be an object when present")
        return
    reject_unknown_keys(
        matrix,
        {"deviceAliases", "osVersionAliases", "minimumDeviceCount", "minimumOSVersionCount"},
        errors,
        "adapter.deviceTest.ios.matrix",
    )
    device_aliases = validate_safe_id_list(matrix.get("deviceAliases"), errors, "adapter.deviceTest.ios.matrix.deviceAliases")
    os_aliases = validate_safe_id_list(matrix.get("osVersionAliases"), errors, "adapter.deviceTest.ios.matrix.osVersionAliases")
    min_devices = validate_positive_int(
        matrix.get("minimumDeviceCount"), errors, "adapter.deviceTest.ios.matrix.minimumDeviceCount"
    )
    min_os = validate_positive_int(
        matrix.get("minimumOSVersionCount"), errors, "adapter.deviceTest.ios.matrix.minimumOSVersionCount"
    )
    if min_devices and device_aliases and min_devices > len(device_aliases):
        errors.append("adapter.deviceTest.ios.matrix.minimumDeviceCount must not exceed deviceAliases count")
    if min_os and os_aliases and min_os > len(os_aliases):
        errors.append("adapter.deviceTest.ios.matrix.minimumOSVersionCount must not exceed osVersionAliases count")


def has_glob_metachar(value: str) -> bool:
    return any(char in value for char in "*?[]{}!")


def looks_like_image_path(value: str) -> bool:
    lowered = value.lower()
    return lowered.endswith((".png", ".jpg", ".jpeg", ".heic")) or any(
        token in lowered for token in ("screenshot", "screen-shot")
    )


def validate_codex_capabilities(value: Any, errors: list[str], path: str) -> list[str]:
    if not isinstance(value, list):
        errors.append(f"{path} must list only computer-use and browser-use")
        return []
    capabilities: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or item not in CODEX_CAPABILITIES:
            errors.append(f"{path} must list only computer-use and browser-use")
            return []
        if item in seen:
            errors.append(f"{path} must not contain duplicates")
            return []
        seen.add(item)
        capabilities.append(item)
    return capabilities


def is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def reject_unknown_keys(value: dict[str, Any], allowed: set[str], errors: list[str], path: str) -> None:
    for key in sorted(set(value) - allowed):
        errors.append(f"{path}.{key} is not allowed")


def require_datetime_string(parent: dict[str, Any], key: str, errors: list[str], path: str) -> str:
    value = require_string(parent, key, errors, path)
    if not value:
        return ""
    if not RFC3339_DATETIME_RE.fullmatch(value):
        errors.append(f"{path}.{key} must be an RFC3339 date-time")
        return value
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        errors.append(f"{path}.{key} must be an RFC3339 date-time")
    return value


def validate_safe_id(value: str, field: str, errors: list[str]) -> None:
    if not SAFE_ID_RE.fullmatch(value):
        errors.append(f"{field} must be a sanitized identifier")


def validate_common_remote_pr_fields(data: dict[str, Any], errors: list[str]) -> None:
    request_id = require_string(data, "requestId", errors, "root")
    if request_id:
        validate_safe_id(request_id, "requestId", errors)

    repository = require_object(data, "repository", errors, "root")
    reject_unknown_keys(repository, {"fullName", "htmlUrl"}, errors, "repository")
    full_name = require_string(repository, "fullName", errors, "repository")
    if full_name and not REPO_FULL_NAME_RE.fullmatch(full_name):
        errors.append("repository.fullName must look like owner/repo")
    require_string(repository, "htmlUrl", errors, "repository")

    pull_request = require_object(data, "pullRequest", errors, "root")
    pr_number = pull_request.get("number")
    if not is_integer(pr_number) or pr_number < 1:
        errors.append("pullRequest.number must be a positive integer")
    require_string(pull_request, "htmlUrl", errors, "pullRequest")

    git = require_object(data, "git", errors, "root")
    reject_unknown_keys(git, {"sha"}, errors, "git")
    sha = require_string(git, "sha", errors, "git")
    if sha and not SHA_RE.fullmatch(sha):
        errors.append("git.sha must be a 40-character commit SHA")


def collect_forbidden_contract_values(value: Any, errors: list[str], path: str = "root") -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            if key in FORBIDDEN_RECEIPT_KEYS or (key not in ALLOWED_SECRET_POLICY_KEYS and SECRET_KEY_RE.search(key)):
                errors.append(f"{path}.{key} is not allowed in sanitized contract data")
            collect_forbidden_contract_values(nested, errors, f"{path}.{key}")
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            collect_forbidden_contract_values(nested, errors, f"{path}[{index}]")
    elif isinstance(value, str):
        for pattern in FORBIDDEN_CONTRACT_TEXT:
            if pattern.search(value):
                errors.append(f"{path} appears to contain private or secret material")
                break


def validate_manual_remote_job_data(job: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    collect_forbidden_contract_values(job, errors)
    reject_unknown_keys(
        job,
        {
            "schemaVersion",
            "kind",
            "requestId",
            "requestedAt",
            "repository",
            "pullRequest",
            "git",
            "target",
            "actions",
            "codexSession",
            "evidencePolicy",
            "gates",
            "requester",
            "validation",
        },
        errors,
        "root",
    )

    if job.get("schemaVersion") != "manual-remote-pr-session/v1":
        errors.append("schemaVersion must be manual-remote-pr-session/v1")
    if job.get("kind") != "manual-remote-pr-session.job-request":
        errors.append("kind must be manual-remote-pr-session.job-request")
    require_datetime_string(job, "requestedAt", errors, "root")
    validate_common_remote_pr_fields(job, errors)

    pull_request = job.get("pullRequest") if isinstance(job.get("pullRequest"), dict) else {}
    reject_unknown_keys(pull_request, {"number", "htmlUrl", "baseRef", "headRef"}, errors, "pullRequest")
    require_string(pull_request, "baseRef", errors, "pullRequest")
    require_string(pull_request, "headRef", errors, "pullRequest")

    target = require_object(job, "target", errors, "root")
    reject_unknown_keys(target, {"hostProfileAlias", "runProfile"}, errors, "target")
    host_alias = require_string(target, "hostProfileAlias", errors, "target")
    run_profile = require_string(target, "runProfile", errors, "target")
    if host_alias:
        validate_safe_id(host_alias, "target.hostProfileAlias", errors)
    if run_profile:
        validate_safe_id(run_profile, "target.runProfile", errors)

    actions = require_object(job, "actions", errors, "root")
    reject_unknown_keys(actions, {"runTests", "launchApp", "createCodexSession", "physicalDevice"}, errors, "actions")
    require_bool(actions, "runTests", errors, "actions")
    require_bool(actions, "launchApp", errors, "actions")
    create_codex_session = require_bool(actions, "createCodexSession", errors, "actions")
    physical_device = require_bool(actions, "physicalDevice", errors, "actions")
    if "commands" in job:
        errors.append("job requests must not contain commands; commands come from private adapters")

    codex_session = job.get("codexSession")
    if codex_session is not None:
        if not isinstance(codex_session, dict):
            errors.append("codexSession must be an object when present")
        else:
            reject_unknown_keys(
                codex_session,
                {"instructions", "surface", "fallbackPolicy", "requiredCapabilities"},
                errors,
                "codexSession",
            )
            instructions = codex_session.get("instructions", "")
            if not isinstance(instructions, str):
                errors.append("codexSession.instructions must be a string")
            elif len(instructions) > 4000:
                errors.append("codexSession.instructions must be 4000 characters or fewer")
            surface = codex_session.get("surface", "cli")
            if surface not in {"cli", "desktop-open", "desktop-session"}:
                errors.append("codexSession.surface must be cli, desktop-open, or desktop-session")
            fallback_policy = codex_session.get("fallbackPolicy", "allow-cli-fallback")
            if fallback_policy not in {"allow-cli-fallback", "require-requested-surface"}:
                errors.append("codexSession.fallbackPolicy must be allow-cli-fallback or require-requested-surface")
            capabilities = validate_codex_capabilities(
                codex_session.get("requiredCapabilities", []),
                errors,
                "codexSession.requiredCapabilities",
            )
            if surface != "desktop-session" and capabilities:
                errors.append("codexSession.requiredCapabilities requires codexSession.surface desktop-session")
            elif capabilities and not create_codex_session:
                errors.append("codexSession.requiredCapabilities requires actions.createCodexSession true")

    evidence = require_object(job, "evidencePolicy", errors, "root")
    reject_unknown_keys(evidence, {"artifactMode", "allowedArtifactGlobs"}, errors, "evidencePolicy")
    artifact_mode = require_string(evidence, "artifactMode", errors, "evidencePolicy")
    if artifact_mode and artifact_mode not in {"receipt-only", "allowlist"}:
        errors.append("evidencePolicy.artifactMode must be receipt-only or allowlist")
    allowed_globs = evidence.get("allowedArtifactGlobs")
    if not isinstance(allowed_globs, list) or not all(isinstance(item, str) and item for item in allowed_globs):
        errors.append("evidencePolicy.allowedArtifactGlobs must be a list of non-empty strings")
    if artifact_mode == "receipt-only" and allowed_globs:
        errors.append("receipt-only jobs must not request allowed artifacts")

    gates = require_object(job, "gates", errors, "root")
    reject_unknown_keys(gates, {"physicalDeviceApproval", "approvalRef"}, errors, "gates")
    approval = require_string(gates, "physicalDeviceApproval", errors, "gates")
    approval_ref = require_string(gates, "approvalRef", errors, "gates", allow_empty=True)
    if approval and approval not in {"disabled", "explicit-private-approval"}:
        errors.append("gates.physicalDeviceApproval must be disabled or explicit-private-approval")
    if physical_device and (approval != "explicit-private-approval" or not approval_ref):
        errors.append("physical-device jobs require explicit-private-approval and a non-empty approvalRef")
    if not physical_device and approval != "disabled":
        errors.append("physical-device approval must be disabled when actions.physicalDevice is false")

    requester = require_object(job, "requester", errors, "root")
    reject_unknown_keys(requester, {"actor", "workflowRunId", "workflowRunAttempt"}, errors, "requester")
    require_string(requester, "actor", errors, "requester")
    require_string(requester, "workflowRunId", errors, "requester")
    require_string(requester, "workflowRunAttempt", errors, "requester")

    validation = require_object(job, "validation", errors, "root")
    reject_unknown_keys(validation, {"status", "validatedAt", "validator"}, errors, "validation")
    if validation.get("status") != "validated":
        errors.append("validation.status must be validated")
    require_datetime_string(validation, "validatedAt", errors, "validation")
    require_string(validation, "validator", errors, "validation")

    return errors


def validate_artifact_reference(artifact: dict[str, Any], errors: list[str], path: str) -> None:
    reject_unknown_keys(artifact, {"label", "path", "sha256", "sizeBytes"}, errors, path)
    require_string(artifact, "label", errors, path)
    artifact_path = require_string(artifact, "path", errors, path)
    if artifact_path.startswith("/") or artifact_path.startswith("~") or ".." in Path(artifact_path).parts:
        errors.append(f"{path}.path must be a relative sanitized path or storage ID")
    if has_control_char(artifact_path):
        errors.append(f"{path}.path must not contain control characters")
    if has_glob_metachar(artifact_path):
        errors.append(f"{path}.path must not contain glob metacharacters")
    sha256 = require_string(artifact, "sha256", errors, path)
    if sha256 and not re.fullmatch(r"^[0-9a-fA-F]{64}$", sha256):
        errors.append(f"{path}.sha256 must be a SHA-256 hex digest")
    if not is_integer(artifact.get("sizeBytes")) or artifact.get("sizeBytes") < 0:
        errors.append(f"{path}.sizeBytes must be a non-negative integer")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_directory_files(path: Path) -> tuple[list[Path], list[str]]:
    errors: list[str] = []
    files: list[Path] = []
    for child in sorted(path.rglob("*"), key=lambda item: item.relative_to(path).as_posix()):
        if child.is_symlink():
            errors.append(f"artifact directory contains symlink: {child.relative_to(path).as_posix()}")
        elif child.is_file():
            files.append(child)
    return files, errors


def sha256_directory_manifest(path: Path, files: list[Path] | None = None) -> tuple[str, list[str]]:
    errors: list[str] = []
    if files is None:
        files, errors = collect_directory_files(path)
    digest = hashlib.sha256()
    digest.update(b"aak-directory-artifact-v1\0")
    for file_path in files:
        relative = file_path.relative_to(path).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(file_path.stat().st_size).encode("ascii"))
        digest.update(b"\0")
        digest.update(sha256_file(file_path).encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest(), errors


def artifact_size_bytes(path: Path) -> tuple[int, list[str]]:
    if path.is_file():
        return path.stat().st_size, []
    files, errors = collect_directory_files(path)
    return sum(file_path.stat().st_size for file_path in files), errors


def artifact_metadata(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    if not path.exists():
        return None, ["artifact path does not exist"]
    if path.is_symlink():
        return None, ["artifact path must not be a symlink"]
    if path.is_file():
        return {
            "path": str(path),
            "kind": "file",
            "sha256": sha256_file(path),
            "sizeBytes": path.stat().st_size,
        }, []
    if path.is_dir():
        files, directory_errors = collect_directory_files(path)
        digest, digest_errors = sha256_directory_manifest(path, files)
        size_bytes = sum(file_path.stat().st_size for file_path in files)
        return {
            "path": str(path),
            "kind": "directory",
            "sha256": digest,
            "sizeBytes": size_bytes,
        }, [*directory_errors, *digest_errors]
    return None, ["artifact path must be a file or directory"]


def ensure_path_under_root(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def path_contains_symlink(root: Path, relative_path: str) -> bool:
    current = root
    for part in Path(relative_path).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def path_segments_match(path_segments: list[str], pattern_segments: list[str]) -> bool:
    if not pattern_segments:
        return not path_segments
    pattern_head, *pattern_tail = pattern_segments
    if pattern_head == "**":
        return any(path_segments_match(path_segments[index:], pattern_tail) for index in range(len(path_segments) + 1))
    if not path_segments:
        return False
    return fnmatch.fnmatchcase(path_segments[0], pattern_head) and path_segments_match(path_segments[1:], pattern_tail)


def artifact_path_matches_allowlist(path: str, allowed_patterns: list[str]) -> bool:
    path_segments = path.split("/")
    matched = False
    for pattern in allowed_patterns:
        negated = pattern.startswith("!")
        effective_pattern = pattern[1:] if negated else pattern
        if not effective_pattern:
            continue
        pattern_matches = path == effective_pattern or path_segments_match(path_segments, effective_pattern.split("/"))
        if pattern_matches:
            matched = not negated
    return matched


def verify_fixture_receipt_artifacts(
    receipt: dict[str, Any],
    *,
    artifact_root: Path,
    allowed_artifact_paths: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    verified: list[dict[str, Any]] = []
    errors: list[str] = []
    root = artifact_root.resolve()
    evidence = receipt.get("evidence")
    artifacts = evidence.get("artifacts") if isinstance(evidence, dict) else []
    artifacts = artifacts or []
    for index, artifact in enumerate(artifacts):
        path_label = f"evidence.artifacts[{index}]"
        if not isinstance(artifact, dict):
            continue
        raw_path = artifact.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            continue
        if (
            Path(raw_path).is_absolute()
            or raw_path.startswith("~")
            or ".." in Path(raw_path).parts
            or has_control_char(raw_path)
            or has_glob_metachar(raw_path)
        ):
            continue
        if allowed_artifact_paths is not None and not artifact_path_matches_allowlist(raw_path, allowed_artifact_paths):
            errors.append(f"{path_label}.path is not covered by adapter artifact allowlist")
            continue
        if path_contains_symlink(root, raw_path):
            errors.append(f"{path_label}.path must not contain symlinks")
            continue

        candidate = (root / raw_path).resolve()
        if not ensure_path_under_root(candidate, root):
            errors.append(f"{path_label}.path resolves outside artifact root")
            continue

        metadata, metadata_errors = artifact_metadata(candidate)
        for error in metadata_errors:
            errors.append(f"{path_label}: {error}")
        if metadata is None:
            continue

        if artifact.get("sha256") != metadata["sha256"]:
            errors.append(f"{path_label}.sha256 does not match artifact contents")
        if artifact.get("sizeBytes") != metadata["sizeBytes"]:
            errors.append(f"{path_label}.sizeBytes does not match artifact contents")

        verified.append({
            "label": artifact.get("label"),
            "path": raw_path,
            "kind": metadata["kind"],
            "sha256": metadata["sha256"],
            "sizeBytes": metadata["sizeBytes"],
        })
    return verified, errors


def write_verified_artifacts_github_output(path: Path, verified_artifacts: list[dict[str, Any]]) -> None:
    paths = [str(artifact["path"]) for artifact in verified_artifacts if artifact.get("path")]
    delimiter = f"AAK_VERIFIED_ARTIFACT_PATHS_{uuid.uuid4().hex}"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"verified_artifact_paths<<{delimiter}\n")
        handle.write("\n".join(paths))
        handle.write(f"\n{delimiter}\n")


def validate_fixture_ui_smoke_receipt_data(receipt: dict[str, Any]) -> list[str]:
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
            "target",
            "commands",
            "evidence",
            "privacy",
            "strongestAttemptedDisproof",
        },
        errors,
        "root",
    )

    if receipt.get("schemaVersion") != "fixture-ui-smoke/v1":
        errors.append("schemaVersion must be fixture-ui-smoke/v1")
    if receipt.get("kind") != "fixture-ui-smoke.receipt":
        errors.append("kind must be fixture-ui-smoke.receipt")

    adapter = require_object(receipt, "adapter", errors, "root")
    reject_unknown_keys(adapter, {"name", "platform"}, errors, "adapter")
    require_string(adapter, "name", errors, "adapter")
    platform_name = require_string(adapter, "platform", errors, "adapter")
    if platform_name and platform_name not in {"macos", "ios"}:
        errors.append("adapter.platform must be macos or ios")

    require_datetime_string(receipt, "startedAt", errors, "root")
    require_datetime_string(receipt, "completedAt", errors, "root")
    result = require_string(receipt, "result", errors, "root")
    if result and result not in {"succeeded", "failed", "canceled", "skipped", "timed-out"}:
        errors.append("result has an unsupported value")

    target = require_object(receipt, "target", errors, "root")
    reject_unknown_keys(
        target,
        {"fixtureBundleIdentifier", "fixtureMode", "nonFixtureAppsTouched", "physicalDeviceActions"},
        errors,
        "target",
    )
    require_string(target, "fixtureBundleIdentifier", errors, "target")
    require_string(target, "fixtureMode", errors, "target")
    non_fixture = require_bool(target, "nonFixtureAppsTouched", errors, "target")
    physical_actions = require_bool(target, "physicalDeviceActions", errors, "target")
    if non_fixture:
        errors.append("target.nonFixtureAppsTouched must be false for a fixture UI smoke receipt")
    if physical_actions:
        errors.append("target.physicalDeviceActions must be false for a fixture UI smoke receipt")

    commands = receipt.get("commands")
    if not isinstance(commands, list) or not commands:
        errors.append("commands must be a non-empty list")
    else:
        for index, command in enumerate(commands):
            path = f"commands[{index}]"
            if not isinstance(command, dict):
                errors.append(f"{path} must be an object")
                continue
            reject_unknown_keys(command, {"id", "class", "summary", "durationSeconds", "exitCode", "result"}, errors, path)
            command_id = require_string(command, "id", errors, path)
            if command_id:
                validate_safe_id(command_id, f"{path}.id", errors)
            command_class = require_string(command, "class", errors, path)
            if command_class:
                validate_safe_id(command_class, f"{path}.class", errors)
            summary = require_string(command, "summary", errors, path)
            if summary and len(summary) > 240:
                errors.append(f"{path}.summary must be 240 characters or fewer")
            duration = command.get("durationSeconds")
            if not is_number(duration) or duration < 0:
                errors.append(f"{path}.durationSeconds must be a non-negative number")
            if not is_integer(command.get("exitCode")):
                errors.append(f"{path}.exitCode must be an integer")
            command_result = require_string(command, "result", errors, path)
            if command_result and command_result not in {"succeeded", "failed", "canceled", "skipped", "timed-out"}:
                errors.append(f"{path}.result has an unsupported value")

    evidence = require_object(receipt, "evidence", errors, "root")
    reject_unknown_keys(
        evidence,
        {"logSubsystem", "logTimeWindow", "expectedEvents", "observedEventCount", "artifacts", "withheld"},
        errors,
        "evidence",
    )
    require_string(evidence, "logSubsystem", errors, "evidence")
    log_time_window = require_string(evidence, "logTimeWindow", errors, "evidence")
    if log_time_window and "/" not in log_time_window:
        errors.append("evidence.logTimeWindow must contain start/end RFC3339 timestamps separated by /")
    elif log_time_window:
        start_text, end_text = log_time_window.split("/", 1)
        for label, value in (("start", start_text), ("end", end_text)):
            if not RFC3339_DATETIME_RE.fullmatch(value):
                errors.append(f"evidence.logTimeWindow {label} must be an RFC3339 date-time")
            else:
                try:
                    datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    errors.append(f"evidence.logTimeWindow {label} must be an RFC3339 date-time")
    expected_events = evidence.get("expectedEvents")
    if not isinstance(expected_events, list) or not expected_events or not all(isinstance(item, str) and item for item in expected_events):
        errors.append("evidence.expectedEvents must be a non-empty list of event names")
    observed_count = evidence.get("observedEventCount")
    if not is_integer(observed_count) or observed_count < 0:
        errors.append("evidence.observedEventCount must be a non-negative integer")
    elif result == "succeeded" and isinstance(expected_events, list) and observed_count < len(expected_events):
        errors.append("evidence.observedEventCount must be at least the expected event count when result is succeeded")

    privacy = require_object(receipt, "privacy", errors, "root")
    reject_unknown_keys(privacy, {"screenshots", "rawAccessibilityTrees", "redactSecrets", "assertions"}, errors, "privacy")
    screenshots_policy = require_string(privacy, "screenshots", errors, "privacy")
    if screenshots_policy and screenshots_policy not in {"none", "sterile-only"}:
        errors.append("privacy.screenshots must be none or sterile-only")
    raw_ax = require_bool(privacy, "rawAccessibilityTrees", errors, "privacy")
    redact = require_bool(privacy, "redactSecrets", errors, "privacy")
    if raw_ax:
        errors.append("privacy.rawAccessibilityTrees must be false for public fixture UI smoke receipts")
    if not redact:
        errors.append("privacy.redactSecrets must be true")
    assertions = privacy.get("assertions")
    if not isinstance(assertions, list) or not assertions or not all(isinstance(item, str) and item for item in assertions):
        errors.append("privacy.assertions must be a non-empty list of strings")

    artifacts = evidence.get("artifacts")
    if not isinstance(artifacts, list):
        errors.append("evidence.artifacts must be a list")
    else:
        for index, artifact in enumerate(artifacts):
            path = f"evidence.artifacts[{index}]"
            if not isinstance(artifact, dict):
                errors.append(f"{path} must be an object")
                continue
            validate_artifact_reference(artifact, errors, path)
            artifact_path = str(artifact.get("path", "")).lower()
            label = str(artifact.get("label", "")).lower()
            looks_like_image = looks_like_image_path(artifact_path) or "screenshot" in label
            if looks_like_image and screenshots_policy != "sterile-only":
                errors.append(f"{path} appears to be a screenshot but privacy.screenshots is not sterile-only")

    withheld = evidence.get("withheld")
    if not isinstance(withheld, list):
        errors.append("evidence.withheld must be a list")
    else:
        for index, artifact in enumerate(withheld):
            path = f"evidence.withheld[{index}]"
            if not isinstance(artifact, dict):
                errors.append(f"{path} must be an object")
                continue
            reject_unknown_keys(artifact, {"label", "reason"}, errors, path)
            require_string(artifact, "label", errors, path)
            require_string(artifact, "reason", errors, path)

    disproof = require_string(receipt, "strongestAttemptedDisproof", errors, "root")
    if disproof and len(disproof) > 500:
        errors.append("strongestAttemptedDisproof must be 500 characters or fewer")

    return errors


def validate_receipt_commands(value: Any, errors: list[str], *, path_prefix: str = "commands", require_non_empty: bool = True) -> None:
    if not isinstance(value, list) or (require_non_empty and not value):
        errors.append(f"{path_prefix} must be a non-empty list" if require_non_empty else f"{path_prefix} must be a list")
        return
    for index, command in enumerate(value):
        path = f"{path_prefix}[{index}]"
        if not isinstance(command, dict):
            errors.append(f"{path} must be an object")
            continue
        reject_unknown_keys(command, {"id", "class", "summary", "durationSeconds", "exitCode", "result"}, errors, path)
        command_id = require_string(command, "id", errors, path)
        if command_id:
            validate_safe_id(command_id, f"{path}.id", errors)
        command_class = require_string(command, "class", errors, path)
        if command_class:
            validate_safe_id(command_class, f"{path}.class", errors)
        summary = require_string(command, "summary", errors, path)
        if summary and len(summary) > 240:
            errors.append(f"{path}.summary must be 240 characters or fewer")
        duration = command.get("durationSeconds")
        if not is_number(duration) or duration < 0:
            errors.append(f"{path}.durationSeconds must be a non-negative number")
        if not is_integer(command.get("exitCode")):
            errors.append(f"{path}.exitCode must be an integer")
        command_result = require_string(command, "result", errors, path)
        if command_result and command_result not in {"succeeded", "failed", "canceled", "skipped", "timed-out"}:
            errors.append(f"{path}.result has an unsupported value")


def validate_evidence_block(evidence: dict[str, Any], errors: list[str], *, screenshots_policy: str, result: str) -> None:
    reject_unknown_keys(
        evidence,
        {"expectedEvents", "observedEventCount", "artifacts", "withheld"},
        errors,
        "evidence",
    )
    expected_events = evidence.get("expectedEvents")
    if not isinstance(expected_events, list) or not expected_events or not all(isinstance(item, str) and item for item in expected_events):
        errors.append("evidence.expectedEvents must be a non-empty list of event names")
    observed_count = evidence.get("observedEventCount")
    if not is_integer(observed_count) or observed_count < 0:
        errors.append("evidence.observedEventCount must be a non-negative integer")
    elif result == "succeeded" and isinstance(expected_events, list) and observed_count < len(expected_events):
        errors.append("evidence.observedEventCount must be at least the expected event count when result is succeeded")

    artifacts = evidence.get("artifacts")
    if not isinstance(artifacts, list):
        errors.append("evidence.artifacts must be a list")
    else:
        for index, artifact in enumerate(artifacts):
            path = f"evidence.artifacts[{index}]"
            if not isinstance(artifact, dict):
                errors.append(f"{path} must be an object")
                continue
            validate_artifact_reference(artifact, errors, path)
            artifact_path = str(artifact.get("path", "")).lower()
            label = str(artifact.get("label", "")).lower()
            looks_like_image = looks_like_image_path(artifact_path) or "screenshot" in label
            if looks_like_image and screenshots_policy != "sterile-only":
                errors.append(f"{path} appears to be a screenshot but privacy.screenshots is not sterile-only")

    withheld = evidence.get("withheld")
    if not isinstance(withheld, list):
        errors.append("evidence.withheld must be a list")
    else:
        for index, artifact in enumerate(withheld):
            path = f"evidence.withheld[{index}]"
            if not isinstance(artifact, dict):
                errors.append(f"{path} must be an object")
                continue
            reject_unknown_keys(artifact, {"label", "reason"}, errors, path)
            require_string(artifact, "label", errors, path)
            require_string(artifact, "reason", errors, path)


def validate_privacy_block(privacy: dict[str, Any], errors: list[str], *, screenshots_policy: str, path_prefix: str = "privacy") -> None:
    reject_unknown_keys(privacy, {"screenshots", "rawAccessibilityTrees", "redactSecrets", "assertions"}, errors, path_prefix)
    screenshots = require_string(privacy, "screenshots", errors, path_prefix)
    if screenshots and screenshots not in {"none", "sterile-only"}:
        errors.append(f"{path_prefix}.screenshots must be none or sterile-only")
    elif screenshots and screenshots != screenshots_policy:
        errors.append(f"{path_prefix}.screenshots must be {screenshots_policy}")
    raw_ax = require_bool(privacy, "rawAccessibilityTrees", errors, path_prefix)
    redact = require_bool(privacy, "redactSecrets", errors, path_prefix)
    if raw_ax:
        errors.append(f"{path_prefix}.rawAccessibilityTrees must be false")
    if not redact:
        errors.append(f"{path_prefix}.redactSecrets must be true")
    assertions = privacy.get("assertions")
    if not isinstance(assertions, list) or not assertions or not all(isinstance(item, str) and item for item in assertions):
        errors.append(f"{path_prefix}.assertions must be a non-empty list of strings")


def validate_ios_physical_device_receipt_data(receipt: dict[str, Any]) -> list[str]:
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
            "mode",
            "deviceTest",
            "approval",
            "target",
            "preflight",
            "commands",
            "evidence",
            "privacy",
            "matrix",
            "strongestAttemptedDisproof",
        },
        errors,
        "root",
    )

    if receipt.get("schemaVersion") != "ios-physical-device/v1":
        errors.append("schemaVersion must be ios-physical-device/v1")
    if receipt.get("kind") != "ios-physical-device.receipt":
        errors.append("kind must be ios-physical-device.receipt")

    adapter = require_object(receipt, "adapter", errors, "root")
    reject_unknown_keys(adapter, {"name", "platform"}, errors, "adapter")
    require_string(adapter, "name", errors, "adapter")
    platform_name = require_string(adapter, "platform", errors, "adapter")
    if platform_name and platform_name != "ios":
        errors.append("adapter.platform must be ios")

    require_datetime_string(receipt, "startedAt", errors, "root")
    require_datetime_string(receipt, "completedAt", errors, "root")
    result = require_string(receipt, "result", errors, "root")
    if result and result not in {"succeeded", "failed", "canceled", "skipped", "timed-out"}:
        errors.append("result has an unsupported value")
    receipt_mode = require_string(receipt, "mode", errors, "root")
    if receipt_mode and receipt_mode not in IOS_PHYSICAL_DEVICE_MODES:
        errors.append("mode must be readiness, smoke, interaction, visual, accessibility, wda, or matrix")
    if receipt_mode != "matrix" and "matrix" in receipt:
        errors.append("matrix is only allowed for matrix receipts")

    device_test = receipt.get("deviceTest")
    if device_test is not None:
        if not isinstance(device_test, dict):
            errors.append("deviceTest must be an object when present")
        else:
            reject_unknown_keys(device_test, {"rung", "status", "backend"}, errors, "deviceTest")
            rung = require_string(device_test, "rung", errors, "deviceTest")
            status = require_string(device_test, "status", errors, "deviceTest")
            backend = require_string(device_test, "backend", errors, "deviceTest")
            if rung and rung not in IOS_DEVICE_TEST_RUNGS:
                errors.append(f"deviceTest.rung must be one of {', '.join(IOS_DEVICE_TEST_RUNGS)}")
            if rung and receipt_mode and rung != receipt_mode:
                errors.append("deviceTest.rung must match receipt mode for executable physical-device receipts")
            if status and status != "executable":
                errors.append("deviceTest.status must be executable for physical-device receipts")
            if backend and backend != "physicalDevice":
                errors.append("deviceTest.backend must be physicalDevice for physical-device receipts")

    approval = require_object(receipt, "approval", errors, "root")
    reject_unknown_keys(approval, {"mode", "approvalRef"}, errors, "approval")
    approval_mode = require_string(approval, "mode", errors, "approval")
    approval_ref = require_string(approval, "approvalRef", errors, "approval")
    if approval_mode and approval_mode != "explicit-private-approval":
        errors.append("approval.mode must be explicit-private-approval")
    if approval_ref and len(approval_ref) > 256:
        errors.append("approval.approvalRef must be 256 characters or fewer")
    if approval_ref:
        validate_safe_id(approval_ref, "approval.approvalRef", errors)

    target = require_object(receipt, "target", errors, "root")
    reject_unknown_keys(
        target,
        {"deviceAlias", "bundleIdentifier", "physicalDeviceActions", "installAttempted", "launchAttempted", "wdaAttempted"},
        errors,
        "target",
    )
    alias = require_string(target, "deviceAlias", errors, "target")
    if alias:
        validate_safe_id(alias, "target.deviceAlias", errors)
    require_string(target, "bundleIdentifier", errors, "target")
    physical_actions = require_bool(target, "physicalDeviceActions", errors, "target")
    if not physical_actions:
        errors.append("target.physicalDeviceActions must be true for a physical-device receipt")
    for key in ("installAttempted", "launchAttempted", "wdaAttempted"):
        require_bool(target, key, errors, "target")
    if receipt_mode == "readiness":
        for key in ("installAttempted", "launchAttempted", "wdaAttempted"):
            if target.get(key):
                errors.append(f"target.{key} must be false for readiness receipts")
    if receipt_mode == "smoke":
        if target.get("wdaAttempted"):
            errors.append("target.wdaAttempted must be false for smoke receipts until WDA evidence policy exists")
        if result == "succeeded":
            for key in ("installAttempted", "launchAttempted"):
                if not target.get(key):
                    errors.append(f"target.{key} must be true for succeeded smoke receipts")
    if receipt_mode == "interaction":
        if target.get("wdaAttempted"):
            errors.append("target.wdaAttempted must be false for interaction receipts until WDA evidence policy exists")
        if result == "succeeded":
            for key in ("installAttempted", "launchAttempted"):
                if not target.get(key):
                    errors.append(f"target.{key} must be true for succeeded interaction receipts")
    if receipt_mode == "visual":
        if target.get("wdaAttempted"):
            errors.append("target.wdaAttempted must be false for visual receipts until WDA evidence policy exists")
        if result == "succeeded":
            for key in ("installAttempted", "launchAttempted"):
                if not target.get(key):
                    errors.append(f"target.{key} must be true for succeeded visual receipts")
    if receipt_mode == "accessibility":
        if target.get("wdaAttempted"):
            errors.append("target.wdaAttempted must be false for accessibility receipts until WDA evidence policy exists")
        if result == "succeeded":
            for key in ("installAttempted", "launchAttempted"):
                if not target.get(key):
                    errors.append(f"target.{key} must be true for succeeded accessibility receipts")
    if receipt_mode == "wda":
        if result == "succeeded":
            for key in ("installAttempted", "launchAttempted", "wdaAttempted"):
                if not target.get(key):
                    errors.append(f"target.{key} must be true for succeeded WDA receipts")
    if receipt_mode == "matrix":
        if target.get("wdaAttempted"):
            errors.append("target.wdaAttempted must be false for matrix receipts")
        if result == "succeeded":
            for key in ("installAttempted", "launchAttempted"):
                if not target.get(key):
                    errors.append(f"target.{key} must be true for succeeded matrix receipts")

    preflight = require_object(receipt, "preflight", errors, "root")
    reject_unknown_keys(
        preflight,
        {"xcodeAvailable", "devicectlAvailable", "deviceResolved", "deviceLocked", "automationModeReady"},
        errors,
        "preflight",
    )
    for key in ("xcodeAvailable", "devicectlAvailable", "deviceResolved", "deviceLocked", "automationModeReady"):
        require_bool(preflight, key, errors, "preflight")
    if result == "succeeded":
        for key in ("xcodeAvailable", "devicectlAvailable", "deviceResolved", "automationModeReady"):
            if not preflight.get(key):
                errors.append(f"preflight.{key} must be true when result is succeeded")
    if result == "succeeded" and preflight.get("deviceLocked"):
        errors.append("preflight.deviceLocked must be false when result is succeeded")

    commands = receipt.get("commands")
    validate_receipt_commands(commands, errors)
    if receipt_mode in {"smoke", "interaction", "visual", "accessibility", "wda", "matrix"} and result == "succeeded" and isinstance(commands, list):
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
    if receipt_mode == "visual" and result == "succeeded" and isinstance(commands, list):
        if not any(isinstance(command, dict) and command.get("class") == "ios-physical-visual" for command in commands):
            errors.append("commands must include an ios-physical-visual command when visual result is succeeded")
    if receipt_mode == "accessibility" and result == "succeeded" and isinstance(commands, list):
        if not any(isinstance(command, dict) and command.get("class") == "ios-physical-accessibility" for command in commands):
            errors.append("commands must include an ios-physical-accessibility command when accessibility result is succeeded")
    if receipt_mode == "wda" and result == "succeeded" and isinstance(commands, list):
        if not any(isinstance(command, dict) and command.get("class") == "ios-physical-wda" for command in commands):
            errors.append("commands must include an ios-physical-wda command when WDA result is succeeded")
    if receipt_mode == "matrix" and result == "succeeded" and isinstance(commands, list):
        if not any(isinstance(command, dict) and command.get("class") == "ios-physical-matrix" for command in commands):
            errors.append("commands must include an ios-physical-matrix command when matrix result is succeeded")

    privacy = require_object(receipt, "privacy", errors, "root")
    reject_unknown_keys(privacy, {"screenshots", "rawAccessibilityTrees", "redactSecrets", "assertions"}, errors, "privacy")
    screenshots_policy = require_string(privacy, "screenshots", errors, "privacy")
    if screenshots_policy and screenshots_policy not in {"none", "sterile-only"}:
        errors.append("privacy.screenshots must be none or sterile-only")
    raw_ax = require_bool(privacy, "rawAccessibilityTrees", errors, "privacy")
    redact = require_bool(privacy, "redactSecrets", errors, "privacy")
    if raw_ax:
        errors.append("privacy.rawAccessibilityTrees must be false for public physical-device receipts")
    if not redact:
        errors.append("privacy.redactSecrets must be true")
    if receipt_mode == "readiness" and screenshots_policy != "none":
        errors.append("privacy.screenshots must be none for readiness receipts")
    if receipt_mode == "smoke" and screenshots_policy != "none":
        errors.append("privacy.screenshots must be none for smoke receipts until sterile screenshot policy is promoted")
    if receipt_mode == "interaction" and screenshots_policy != "none":
        errors.append("privacy.screenshots must be none for interaction receipts until sterile screenshot policy is promoted")
    if receipt_mode == "visual" and screenshots_policy != "sterile-only":
        errors.append("privacy.screenshots must be sterile-only for visual receipts")
    if receipt_mode == "accessibility" and screenshots_policy != "none":
        errors.append("privacy.screenshots must be none for accessibility receipts")
    if receipt_mode == "wda" and screenshots_policy != "none":
        errors.append("privacy.screenshots must be none for WDA receipts")
    if receipt_mode == "matrix" and screenshots_policy != "none":
        errors.append("privacy.screenshots must be none for matrix receipts")
    assertions = privacy.get("assertions")
    if not isinstance(assertions, list) or not assertions or not all(isinstance(item, str) and item for item in assertions):
        errors.append("privacy.assertions must be a non-empty list of strings")

    evidence = require_object(receipt, "evidence", errors, "root")
    validate_evidence_block(evidence, errors, screenshots_policy=screenshots_policy, result=result)
    if receipt_mode == "smoke" and result == "succeeded":
        expected_events = evidence.get("expectedEvents")
        if isinstance(expected_events, list):
            for event_name in ("approved-app-installed", "approved-app-launched"):
                if event_name not in expected_events:
                    errors.append(f"evidence.expectedEvents must include {event_name} for succeeded smoke receipts")
    if receipt_mode == "interaction" and result == "succeeded":
        expected_events = evidence.get("expectedEvents")
        if isinstance(expected_events, list):
            for event_name in ("approved-app-installed", "approved-app-launched", "approved-app-interacted"):
                if event_name not in expected_events:
                    errors.append(f"evidence.expectedEvents must include {event_name} for succeeded interaction receipts")
    if receipt_mode == "visual" and result == "succeeded":
        expected_events = evidence.get("expectedEvents")
        if isinstance(expected_events, list):
            for event_name in ("approved-app-installed", "approved-app-launched", "approved-sterile-visual-attested"):
                if event_name not in expected_events:
                    errors.append(f"evidence.expectedEvents must include {event_name} for succeeded visual receipts")
        withheld = evidence.get("withheld")
        if isinstance(withheld, list):
            if not any(isinstance(item, dict) and item.get("label") == "sterile-screenshots" for item in withheld):
                errors.append("evidence.withheld must include sterile-screenshots for no-upload visual receipts")
    if receipt_mode == "accessibility" and result == "succeeded":
        expected_events = evidence.get("expectedEvents")
        if isinstance(expected_events, list):
            for event_name in ("approved-app-installed", "approved-app-launched", "approved-accessibility-assertions-checked"):
                if event_name not in expected_events:
                    errors.append(f"evidence.expectedEvents must include {event_name} for succeeded accessibility receipts")
        withheld = evidence.get("withheld")
        if isinstance(withheld, list):
            if not any(isinstance(item, dict) and item.get("label") == "raw-accessibility-trees" for item in withheld):
                errors.append("evidence.withheld must include raw-accessibility-trees for accessibility receipts")
    if receipt_mode == "wda" and result == "succeeded":
        expected_events = evidence.get("expectedEvents")
        if isinstance(expected_events, list):
            for event_name in ("approved-app-installed", "approved-app-launched", "approved-wda-session-attested"):
                if event_name not in expected_events:
                    errors.append(f"evidence.expectedEvents must include {event_name} for succeeded WDA receipts")
        withheld = evidence.get("withheld")
        if isinstance(withheld, list):
            if not any(isinstance(item, dict) and item.get("label") == "raw-wda-session" for item in withheld):
                errors.append("evidence.withheld must include raw-wda-session for WDA receipts")
    if receipt_mode == "matrix" and result == "succeeded":
        expected_events = evidence.get("expectedEvents")
        if isinstance(expected_events, list):
            for event_name in ("approved-app-installed", "approved-app-launched", "approved-device-matrix-covered"):
                if event_name not in expected_events:
                    errors.append(f"evidence.expectedEvents must include {event_name} for succeeded matrix receipts")
        withheld = evidence.get("withheld")
        if isinstance(withheld, list):
            if not any(isinstance(item, dict) and item.get("label") == "raw-device-inventory" for item in withheld):
                errors.append("evidence.withheld must include raw-device-inventory for matrix receipts")
    if receipt_mode == "matrix":
        validate_matrix_receipt_block(receipt.get("matrix"), errors, result=result)

    disproof = require_string(receipt, "strongestAttemptedDisproof", errors, "root")
    if disproof and len(disproof) > 500:
        errors.append("strongestAttemptedDisproof must be 500 characters or fewer")

    return errors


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
    require_string(adapter, "name", errors, "adapter")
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
    if approval_ref and len(approval_ref) > 256:
        errors.append("approval.approvalRef must be 256 characters or fewer")
    if approval_ref:
        validate_safe_id(approval_ref, "approval.approvalRef", errors)

    target = require_object(receipt, "target", errors, "root")
    reject_unknown_keys(
        target,
        {"deviceAlias", "physicalDeviceActions", "appInstalled", "appLaunched", "wdaCleanupAttempted"},
        errors,
        "target",
    )
    alias = require_string(target, "deviceAlias", errors, "target")
    if alias:
        validate_safe_id(alias, "target.deviceAlias", errors)
    physical_actions = require_bool(target, "physicalDeviceActions", errors, "target")
    if not physical_actions:
        errors.append("target.physicalDeviceActions must be true for an iOS device-lab health receipt")
    for key in ("appInstalled", "appLaunched"):
        value = require_bool(target, key, errors, "target")
        if value:
            errors.append(f"target.{key} must be false for an iOS device-lab health receipt")
    if "wdaCleanupAttempted" in target:
        require_bool(target, "wdaCleanupAttempted", errors, "target")

    lab = require_object(receipt, "lab", errors, "root")
    reject_unknown_keys(
        lab,
        {"xcodeAvailable", "devicectlAvailable", "deviceResolved", "deviceLocked", "automationModeReady", "wdaProcessClean"},
        errors,
        "lab",
    )
    for key in ("xcodeAvailable", "devicectlAvailable", "deviceResolved", "deviceLocked", "automationModeReady"):
        require_bool(lab, key, errors, "lab")
    if "wdaProcessClean" in lab:
        require_bool(lab, "wdaProcessClean", errors, "lab")
    if result == "succeeded":
        for key in ("xcodeAvailable", "devicectlAvailable", "deviceResolved", "automationModeReady"):
            if not lab.get(key):
                errors.append(f"lab.{key} must be true when result is succeeded")
        if lab.get("deviceLocked"):
            errors.append("lab.deviceLocked must be false when result is succeeded")

    commands = receipt.get("commands")
    validate_receipt_commands(commands, errors)
    if result == "succeeded" and isinstance(commands, list):
        for index, command in enumerate(commands):
            if not isinstance(command, dict):
                continue
            if command.get("result") != "succeeded":
                errors.append(f"commands[{index}].result must be succeeded when receipt result is succeeded")
            if command.get("exitCode") != 0:
                errors.append(f"commands[{index}].exitCode must be 0 when receipt result is succeeded")
        if not any(isinstance(command, dict) and command.get("class") == "ios-device-lab-health" for command in commands):
            errors.append("commands must include an ios-device-lab-health command when result is succeeded")

    privacy = require_object(receipt, "privacy", errors, "root")
    validate_privacy_block(privacy, errors, screenshots_policy="none")

    evidence = require_object(receipt, "evidence", errors, "root")
    validate_evidence_block(evidence, errors, screenshots_policy="none", result=result)
    artifacts = evidence.get("artifacts")
    if isinstance(artifacts, list) and artifacts:
        errors.append("evidence.artifacts must be empty for lab-health receipts")
    expected_events = evidence.get("expectedEvents")
    if isinstance(expected_events, list):
        public_lab_events = {
            "xcode-available",
            "devicectl-available",
            "approved-device-resolved",
            "device-unlocked",
            "automation-mode-ready",
        }
        if all(isinstance(event_name, str) for event_name in expected_events):
            event_set = set(expected_events)
            if len(event_set) != len(expected_events) or not event_set.issubset(public_lab_events):
                errors.append("evidence.expectedEvents must use only the public lab-health event set")
            if result == "succeeded" and event_set != public_lab_events:
                errors.append("evidence.expectedEvents must exactly match the public lab-health event set")
                for event_name in public_lab_events:
                    if event_name not in expected_events:
                        errors.append(f"evidence.expectedEvents must include {event_name} for succeeded lab-health receipts")
    withheld = evidence.get("withheld")
    if isinstance(withheld, list):
        labels = {item.get("label") for item in withheld if isinstance(item, dict)}
        for label in ("raw-device-inventory", "raw-preflight-log"):
            if label not in labels:
                errors.append(f"evidence.withheld must include {label}")

    disproof = require_string(receipt, "strongestAttemptedDisproof", errors, "root")
    if disproof and len(disproof) > 500:
        errors.append("strongestAttemptedDisproof must be 500 characters or fewer")

    return errors


def validate_matrix_receipt_block(matrix: Any, errors: list[str], *, result: str) -> None:
    if not isinstance(matrix, dict):
        errors.append("matrix must be an object for matrix receipts")
        return
    reject_unknown_keys(
        matrix,
        {"deviceAliasCount", "osVersionAliasCount", "coveredDeviceAliases", "coveredOSVersionAliases"},
        errors,
        "matrix",
    )
    device_count = matrix.get("deviceAliasCount")
    os_count = matrix.get("osVersionAliasCount")
    if not is_integer(device_count) or device_count < 0:
        errors.append("matrix.deviceAliasCount must be a non-negative integer")
    if not is_integer(os_count) or os_count < 0:
        errors.append("matrix.osVersionAliasCount must be a non-negative integer")
    devices = validate_safe_id_list(matrix.get("coveredDeviceAliases"), errors, "matrix.coveredDeviceAliases")
    os_versions = validate_safe_id_list(matrix.get("coveredOSVersionAliases"), errors, "matrix.coveredOSVersionAliases")
    if is_integer(device_count) and devices and device_count != len(devices):
        errors.append("matrix.deviceAliasCount must match coveredDeviceAliases count")
    if is_integer(os_count) and os_versions and os_count != len(os_versions):
        errors.append("matrix.osVersionAliasCount must match coveredOSVersionAliases count")
    if result == "succeeded":
        if is_integer(device_count) and device_count < 1:
            errors.append("matrix.deviceAliasCount must be positive when result is succeeded")
        if is_integer(os_count) and os_count < 1:
            errors.append("matrix.osVersionAliasCount must be positive when result is succeeded")


def validate_matrix_receipt_against_adapter(receipt: dict[str, Any], adapter: dict[str, Any], errors: list[str]) -> None:
    if receipt.get("mode") != "matrix":
        return

    matrix = receipt.get("matrix")
    if not isinstance(matrix, dict):
        return

    adapter_matrix = (
        (adapter.get("deviceTest") if isinstance(adapter.get("deviceTest"), dict) else {})
        .get("ios", {})
    )
    if isinstance(adapter_matrix, dict):
        adapter_matrix = adapter_matrix.get("matrix")
    if not isinstance(adapter_matrix, dict):
        errors.append("adapter.deviceTest.ios.matrix is required to validate matrix receipts")
        return

    covered_devices = sanitized_aliases_or_none(matrix.get("coveredDeviceAliases"))
    covered_os_versions = sanitized_aliases_or_none(matrix.get("coveredOSVersionAliases"))
    approved_devices = sanitized_aliases_or_none(adapter_matrix.get("deviceAliases"))
    approved_os_versions = sanitized_aliases_or_none(adapter_matrix.get("osVersionAliases"))
    min_devices = adapter_matrix.get("minimumDeviceCount")
    min_os_versions = adapter_matrix.get("minimumOSVersionCount")

    if covered_devices is not None and approved_devices is not None:
        if not set(covered_devices).issubset(set(approved_devices)):
            errors.append("matrix.coveredDeviceAliases must be approved by adapter.deviceTest.ios.matrix.deviceAliases")
        if is_integer(min_devices) and len(covered_devices) < min_devices:
            errors.append("matrix.coveredDeviceAliases must satisfy adapter.deviceTest.ios.matrix.minimumDeviceCount")

    if covered_os_versions is not None and approved_os_versions is not None:
        if not set(covered_os_versions).issubset(set(approved_os_versions)):
            errors.append("matrix.coveredOSVersionAliases must be approved by adapter.deviceTest.ios.matrix.osVersionAliases")
        if is_integer(min_os_versions) and len(covered_os_versions) < min_os_versions:
            errors.append("matrix.coveredOSVersionAliases must satisfy adapter.deviceTest.ios.matrix.minimumOSVersionCount")


def sanitized_aliases_or_none(value: Any) -> list[str] | None:
    if not isinstance(value, list) or not value:
        return None
    aliases: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not SAFE_ID_RE.fullmatch(item) or item in seen:
            return None
        seen.add(item)
        aliases.append(item)
    return aliases


def validate_manual_remote_receipt_data(receipt: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    collect_forbidden_contract_values(receipt, errors)
    reject_unknown_keys(
        receipt,
        {
            "schemaVersion",
            "kind",
            "requestId",
            "repository",
            "pullRequest",
            "git",
            "hostProfileAlias",
            "startedAt",
            "completedAt",
            "result",
            "commands",
            "launch",
            "codexSession",
            "physicalDevice",
            "artifacts",
            "redactions",
        },
        errors,
        "root",
    )

    if receipt.get("schemaVersion") != "manual-remote-pr-session/v1":
        errors.append("schemaVersion must be manual-remote-pr-session/v1")
    if receipt.get("kind") != "manual-remote-pr-session.receipt":
        errors.append("kind must be manual-remote-pr-session.receipt")
    validate_common_remote_pr_fields(receipt, errors)

    pull_request = receipt.get("pullRequest") if isinstance(receipt.get("pullRequest"), dict) else {}
    reject_unknown_keys(pull_request, {"number", "htmlUrl"}, errors, "pullRequest")
    host_alias = require_string(receipt, "hostProfileAlias", errors, "root")
    if host_alias:
        validate_safe_id(host_alias, "hostProfileAlias", errors)
    require_datetime_string(receipt, "startedAt", errors, "root")
    require_datetime_string(receipt, "completedAt", errors, "root")
    result = require_string(receipt, "result", errors, "root")
    if result and result not in {"succeeded", "failed", "canceled", "rejected", "timed-out"}:
        errors.append("result must be succeeded, failed, canceled, rejected, or timed-out")

    commands = receipt.get("commands")
    if not isinstance(commands, list):
        errors.append("commands must be a list")
    else:
        for index, command in enumerate(commands):
            path = f"commands[{index}]"
            if not isinstance(command, dict):
                errors.append(f"{path} must be an object")
                continue
            reject_unknown_keys(command, {"id", "class", "summary", "durationSeconds", "exitCode", "result"}, errors, path)
            command_id = require_string(command, "id", errors, path)
            if command_id:
                validate_safe_id(command_id, f"{path}.id", errors)
            command_class = require_string(command, "class", errors, path)
            if command_class:
                validate_safe_id(command_class, f"{path}.class", errors)
            summary = require_string(command, "summary", errors, path)
            if summary and len(summary) > 240:
                errors.append(f"{path}.summary must be 240 characters or fewer")
            duration = command.get("durationSeconds")
            if not is_number(duration) or duration < 0:
                errors.append(f"{path}.durationSeconds must be a non-negative number")
            if not is_integer(command.get("exitCode")):
                errors.append(f"{path}.exitCode must be an integer")
            command_result = require_string(command, "result", errors, path)
            if command_result and command_result not in {"succeeded", "failed", "canceled", "skipped", "timed-out"}:
                errors.append(f"{path}.result has an unsupported value")

    launch = require_object(receipt, "launch", errors, "root")
    reject_unknown_keys(launch, {"requested", "result"}, errors, "launch")
    require_bool(launch, "requested", errors, "launch")
    launch_result = require_string(launch, "result", errors, "launch")
    if launch_result and launch_result not in {"not-requested", "succeeded", "failed", "skipped"}:
        errors.append("launch.result has an unsupported value")

    codex = require_object(receipt, "codexSession", errors, "root")
    reject_unknown_keys(
        codex,
        {
            "requested",
            "created",
            "sessionRef",
            "instructionsDigest",
            "surfaceRequested",
            "surfaceCreated",
            "fallbackUsed",
            "requiredCapabilities",
            "capabilitiesAvailable",
        },
        errors,
        "codexSession",
    )
    require_bool(codex, "requested", errors, "codexSession")
    created = require_bool(codex, "created", errors, "codexSession")
    require_string(codex, "sessionRef", errors, "codexSession", allow_empty=True)
    require_string(codex, "instructionsDigest", errors, "codexSession", allow_empty=True)
    surface_keys = {
        "surfaceRequested",
        "surfaceCreated",
        "fallbackUsed",
        "requiredCapabilities",
        "capabilitiesAvailable",
    }
    if surface_keys.intersection(codex):
        for key in surface_keys:
            if key not in codex:
                errors.append(f"codexSession.{key} is required when any Codex surface receipt field is present")
        surface_requested = require_string(codex, "surfaceRequested", errors, "codexSession")
        if surface_requested not in {"cli", "desktop-open", "desktop-session"}:
            errors.append("codexSession.surfaceRequested must be cli, desktop-open, or desktop-session")
        surface_created = require_string(codex, "surfaceCreated", errors, "codexSession")
        if surface_created not in {"none", "cli", "desktop-open", "desktop-session"}:
            errors.append("codexSession.surfaceCreated must be none, cli, desktop-open, or desktop-session")
        elif created is False and surface_created != "none":
            errors.append("codexSession.surfaceCreated must be none when codexSession.created is false")
        elif created is True and surface_created == "none":
            errors.append("codexSession.surfaceCreated must not be none when codexSession.created is true")
        fallback_used = require_bool(codex, "fallbackUsed", errors, "codexSession")
        if created is True and surface_created not in {"", "none"} and surface_requested != surface_created and not fallback_used:
            errors.append("codexSession.fallbackUsed must be true when surfaceCreated differs from surfaceRequested")
        for key in ("requiredCapabilities", "capabilitiesAvailable"):
            validate_codex_capabilities(codex.get(key), errors, f"codexSession.{key}")

    physical = require_object(receipt, "physicalDevice", errors, "root")
    reject_unknown_keys(physical, {"requested", "gate", "approvalRef"}, errors, "physicalDevice")
    physical_requested = require_bool(physical, "requested", errors, "physicalDevice")
    gate = require_string(physical, "gate", errors, "physicalDevice")
    approval_ref = require_string(physical, "approvalRef", errors, "physicalDevice", allow_empty=True)
    if gate and gate not in {"disabled", "explicit-private-approval"}:
        errors.append("physicalDevice.gate must be disabled or explicit-private-approval")
    if physical_requested and (gate != "explicit-private-approval" or not approval_ref):
        errors.append("physical-device receipts require explicit-private-approval and a non-empty approvalRef")
    if not physical_requested and gate != "disabled":
        errors.append("physicalDevice.gate must be disabled when physicalDevice.requested is false")

    artifacts = require_object(receipt, "artifacts", errors, "root")
    reject_unknown_keys(artifacts, {"allowed", "withheld"}, errors, "artifacts")
    allowed = artifacts.get("allowed")
    if not isinstance(allowed, list):
        errors.append("artifacts.allowed must be a list")
    else:
        for index, artifact in enumerate(allowed):
            path = f"artifacts.allowed[{index}]"
            if not isinstance(artifact, dict):
                errors.append(f"{path} must be an object")
                continue
            validate_artifact_reference(artifact, errors, path)

    withheld = artifacts.get("withheld")
    if not isinstance(withheld, list):
        errors.append("artifacts.withheld must be a list")
    else:
        for index, artifact in enumerate(withheld):
            path = f"artifacts.withheld[{index}]"
            if not isinstance(artifact, dict):
                errors.append(f"{path} must be an object")
                continue
            reject_unknown_keys(artifact, {"label", "reason"}, errors, path)
            require_string(artifact, "label", errors, path)
            require_string(artifact, "reason", errors, path)

    redactions = receipt.get("redactions")
    if not isinstance(redactions, list) or not all(isinstance(item, str) and item for item in redactions):
        errors.append("redactions must be a list of non-empty strings")

    return errors


def load_and_validate_adapter(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    adapter, errors = load_json_file(path)
    if adapter is None:
        return None, errors
    return adapter, validate_adapter_data(adapter)


def summarize_ci(ci: Any) -> dict[str, Any]:
    if not isinstance(ci, dict):
        return {"configured": False}
    return {
        "configured": bool(ci),
        "appleAgentKitRefPinned": bool(ci.get("appleAgentKitRef")),
        "macosRunnerConfigured": bool(ci.get("macosRunner")),
        "macosRunnerLabelCount": len(ci.get("macosRunnerLabels") or []),
        "physicalRunnerLabelCount": len(ci.get("physicalRunnerLabels") or []),
    }


def summarize_privacy(privacy: Any) -> dict[str, Any]:
    if not isinstance(privacy, dict):
        return {"configured": False}
    return {
        "configured": bool(privacy),
        "redactSecrets": privacy.get("redactSecrets") is True,
        "screenshots": privacy.get("screenshots") if privacy.get("screenshots") in {"none", "sterile-only"} else "unspecified",
    }


def summarize_automation(automation: Any) -> dict[str, Any]:
    if not isinstance(automation, dict):
        return {"configured": False}
    return {
        "configured": bool(automation),
        "fixtureBundleIdentifierConfigured": bool(automation.get("fixtureBundleIdentifier")),
        "fixtureSmokeCommandConfigured": bool(automation.get("fixtureSmokeCommand")),
        "logSubsystemConfigured": bool(automation.get("logSubsystem")),
        "fixtureReceiptPathConfigured": bool(automation.get("fixtureReceiptPath")),
        "allowedEvidenceCount": len(automation.get("allowedEvidence") or []),
        "allowedArtifactGlobCount": len(automation.get("allowedArtifactGlobs") or []),
    }


def summarize_physical_device(physical_device: Any) -> dict[str, Any]:
    if not isinstance(physical_device, dict):
        return {"configured": False}
    return {
        "configured": bool(physical_device),
        "deviceAliasConfigured": bool(physical_device.get("deviceAlias")),
        "readinessCommandConfigured": bool(physical_device.get("readinessCommand")),
        "smokeCommandConfigured": bool(physical_device.get("smokeCommand")),
        "interactionCommandConfigured": bool(physical_device.get("interactionCommand")),
        "visualCommandConfigured": bool(physical_device.get("visualCommand")),
        "accessibilityCommandConfigured": bool(physical_device.get("accessibilityCommand")),
        "wdaCommandConfigured": bool(physical_device.get("wdaCommand")),
        "matrixCommandConfigured": bool(physical_device.get("matrixCommand")),
        "wdaOptIn": physical_device.get("wdaOptIn") is True,
        "receiptPathConfigured": bool(physical_device.get("receiptPath")),
        "allowedEvidenceCount": len(physical_device.get("allowedEvidence") or []),
        "allowedArtifactGlobCount": len(physical_device.get("allowedArtifactGlobs") or []),
        "privateEnvCount": len(physical_device.get("privateEnv") or []),
    }


def summarize_device_test(device_test: Any) -> dict[str, Any]:
    if not isinstance(device_test, dict):
        return {"configured": False}
    ladder = ((device_test.get("ios") or {}).get("ladder") or []) if isinstance(device_test.get("ios"), dict) else []
    executable = [
        rung.get("id")
        for rung in ladder
        if isinstance(rung, dict) and rung.get("status") == "executable" and rung.get("id") in IOS_DEVICE_TEST_EXECUTABLE_RUNGS
    ]
    planned = [
        rung.get("id")
        for rung in ladder
        if isinstance(rung, dict) and rung.get("status") in {"planned", "blocked"}
    ]
    return {
        "configured": bool(device_test),
        "iosLadderRungCount": len(ladder) if isinstance(ladder, list) else 0,
        "iosExecutableRungs": executable,
        "iosFutureRungs": planned,
    }


def summarize_adapter(adapter: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": adapter.get("name"),
        "platforms": sorted((adapter.get("platforms") or {}).keys()),
        "ci": summarize_ci(adapter.get("ci")),
        "automation": summarize_automation(adapter.get("automation")),
        "physicalDevice": summarize_physical_device(adapter.get("physicalDevice")),
        "deviceTest": summarize_device_test(adapter.get("deviceTest")),
        "privacy": summarize_privacy(adapter.get("privacy")),
    }


def command_validate_adapter_path(path: Path, *, json_output: bool = False) -> int:
    adapter, errors = load_and_validate_adapter(path)
    if errors:
        if json_output:
            emit_json({"ok": False, "path": str(path), "errors": errors})
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1

    assert adapter is not None
    if json_output:
        emit_json({"ok": True, "path": str(path), "adapter": summarize_adapter(adapter)})
    else:
        print(f"valid adapter: {adapter['name']}")
    return 0


def command_validate_manual_remote_job_path(path: Path, *, json_output: bool = False) -> int:
    job, errors = load_json_file(path)
    if job is not None:
        errors.extend(validate_manual_remote_job_data(job))
    if errors:
        if json_output:
            emit_json({"ok": False, "path": str(path), "errors": errors})
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1
    assert job is not None
    if json_output:
        emit_json({
            "ok": True,
            "path": str(path),
            "requestId": job.get("requestId"),
            "sha": (job.get("git") or {}).get("sha"),
            "physical_device_actions": bool((job.get("actions") or {}).get("physicalDevice")),
        })
    else:
        print(f"valid manual remote PR job: {job['requestId']}")
    return 0


def command_validate_manual_remote_receipt_path(path: Path, *, json_output: bool = False) -> int:
    receipt, errors = load_json_file(path)
    if receipt is not None:
        errors.extend(validate_manual_remote_receipt_data(receipt))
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
            "requestId": receipt.get("requestId"),
            "result": receipt.get("result"),
            "physical_device_actions": bool((receipt.get("physicalDevice") or {}).get("requested")),
        })
    else:
        print(f"valid manual remote PR receipt: {receipt['requestId']}")
    return 0


def command_validate_fixture_ui_smoke_receipt_path(
    path: Path,
    *,
    json_output: bool = False,
    verify_artifacts: bool = False,
    artifact_root: Path | None = None,
    github_output: Path | None = None,
    adapter_path: Path | None = None,
    platform_name: str = "macos",
) -> int:
    receipt, errors = load_json_file(path)
    verified_artifacts: list[dict[str, Any]] = []
    allowed_artifact_paths: list[str] | None = None
    if adapter_path is not None:
        adapter, adapter_errors = load_and_validate_adapter(adapter_path.expanduser().resolve())
        errors.extend(adapter_errors)
        if adapter is not None:
            plan, plan_errors = build_fixture_ui_smoke_plan(adapter, platform_name=platform_name)
            errors.extend(plan_errors)
            allowed_artifact_paths = [str(item) for item in (plan.get("artifactPaths") or [])]
    if receipt is not None:
        errors.extend(validate_fixture_ui_smoke_receipt_data(receipt))
        if verify_artifacts:
            resolved_root = artifact_root.expanduser().resolve() if artifact_root is not None else Path.cwd().resolve()
            verified_artifacts, artifact_errors = verify_fixture_receipt_artifacts(
                receipt,
                artifact_root=resolved_root,
                allowed_artifact_paths=allowed_artifact_paths,
            )
            errors.extend(artifact_errors)
    if errors:
        if json_output:
            payload: dict[str, Any] = {"ok": False, "path": str(path), "errors": errors}
            if verify_artifacts:
                payload["verifiedArtifacts"] = verified_artifacts
            emit_json(payload)
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1
    assert receipt is not None
    if github_output is not None:
        if not verify_artifacts:
            eprint("error: --github-output requires --verify-artifacts")
            return 1
        write_verified_artifacts_github_output(github_output, verified_artifacts)
    if json_output:
        payload = {
            "ok": True,
            "path": str(path),
            "result": receipt.get("result"),
            "fixtureBundleIdentifier": (receipt.get("target") or {}).get("fixtureBundleIdentifier"),
            "physical_device_actions": bool((receipt.get("target") or {}).get("physicalDeviceActions")),
        }
        if verify_artifacts:
            payload["verifiedArtifacts"] = verified_artifacts
        emit_json(payload)
    else:
        print(f"valid fixture UI smoke receipt: {(receipt.get('target') or {}).get('fixtureBundleIdentifier')}")
        if verify_artifacts:
            print(f"verified artifacts: {len(verified_artifacts)}")
    return 0


def command_validate_ios_physical_device_receipt_path(
    path: Path,
    *,
    json_output: bool = False,
    verify_artifacts: bool = False,
    artifact_root: Path | None = None,
    github_output: Path | None = None,
    adapter_path: Path | None = None,
    expected_mode: str | None = None,
    expected_approval_ref: str | None = None,
) -> int:
    receipt, errors = load_json_file(path)
    verified_artifacts: list[dict[str, Any]] = []
    allowed_artifact_paths: list[str] | None = None
    adapter_plan: dict[str, Any] | None = None
    adapter_data: dict[str, Any] | None = None
    if adapter_path is not None:
        adapter, adapter_errors = load_and_validate_adapter(adapter_path.expanduser().resolve())
        errors.extend(adapter_errors)
        if adapter is not None:
            adapter_data = adapter
            plan, plan_errors = build_ios_physical_device_plan(adapter, mode="receipt")
            errors.extend(plan_errors)
            adapter_plan = plan
            allowed_artifact_paths = [str(item) for item in (plan.get("artifactPaths") or [])]
    if receipt is not None:
        errors.extend(validate_ios_physical_device_receipt_data(receipt))
        if expected_mode is not None and receipt.get("mode") != expected_mode:
            errors.append("mode must match the workflow dispatch mode")
        approval = receipt.get("approval") if isinstance(receipt.get("approval"), dict) else {}
        if expected_approval_ref is not None and approval.get("approvalRef") != expected_approval_ref:
            errors.append("approval.approvalRef must match the workflow dispatch approval_ref")
        if adapter_plan is not None:
            target = receipt.get("target") if isinstance(receipt.get("target"), dict) else {}
            if target.get("deviceAlias") != adapter_plan.get("deviceAlias"):
                errors.append("target.deviceAlias must match adapter.physicalDevice.deviceAlias")
            if target.get("bundleIdentifier") != adapter_plan.get("bundleIdentifier"):
                errors.append("target.bundleIdentifier must match adapter.platforms.ios.bundleIdentifier")
        if adapter_data is not None:
            validate_matrix_receipt_against_adapter(receipt, adapter_data, errors)
        if verify_artifacts:
            resolved_root = artifact_root.expanduser().resolve() if artifact_root is not None else Path.cwd().resolve()
            verified_artifacts, artifact_errors = verify_fixture_receipt_artifacts(
                receipt,
                artifact_root=resolved_root,
                allowed_artifact_paths=allowed_artifact_paths,
            )
            errors.extend(artifact_errors)
    if errors:
        if json_output:
            payload: dict[str, Any] = {"ok": False, "path": str(path), "errors": errors}
            if verify_artifacts:
                payload["verifiedArtifacts"] = verified_artifacts
            emit_json(payload)
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1
    assert receipt is not None
    if github_output is not None:
        if not verify_artifacts:
            eprint("error: --github-output requires --verify-artifacts")
            return 1
        write_verified_artifacts_github_output(github_output, verified_artifacts)
    if json_output:
        payload = {
            "ok": True,
            "path": str(path),
            "result": receipt.get("result"),
            "deviceAlias": (receipt.get("target") or {}).get("deviceAlias"),
            "physical_device_actions": bool((receipt.get("target") or {}).get("physicalDeviceActions")),
        }
        if verify_artifacts:
            payload["verifiedArtifacts"] = verified_artifacts
        emit_json(payload)
    else:
        print(f"valid iOS physical-device receipt: {(receipt.get('target') or {}).get('deviceAlias')}")
        if verify_artifacts:
            print(f"verified artifacts: {len(verified_artifacts)}")
    return 0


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
            plan, plan_errors = build_ios_device_lab_health_plan(adapter)
            errors.extend(plan_errors)
            adapter_plan = plan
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


def command_hash_artifact(args: argparse.Namespace) -> int:
    path = Path(args.path).expanduser().resolve()
    metadata, errors = artifact_metadata(path)
    if errors:
        if args.json:
            emit_json({"ok": False, "errors": errors})
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1
    assert metadata is not None
    if args.json:
        emit_json({
            "ok": True,
            "kind": metadata["kind"],
            "sha256": metadata["sha256"],
            "sizeBytes": metadata["sizeBytes"],
        })
    else:
        print(metadata["sha256"])
    return 0


def build_fixture_ui_smoke_plan(adapter: dict[str, Any], *, platform_name: str = "macos") -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    if platform_name not in {"macos", "ios"}:
        errors.append("platform must be macos or ios")

    platforms = require_object(adapter, "platforms", errors, "adapter")
    platform_config: dict[str, Any] = {}
    if platform_name:
        platform_config = platforms.get(platform_name) if isinstance(platforms.get(platform_name), dict) else {}
        if not platform_config:
            errors.append(f"adapter.platforms.{platform_name} must be configured for fixture UI smoke")

    automation = require_object(adapter, "automation", errors, "adapter")
    privacy = require_object(adapter, "privacy", errors, "adapter")

    fixture_bundle = require_string(automation, "fixtureBundleIdentifier", errors, "adapter.automation")
    fixture_command = require_string(automation, "fixtureSmokeCommand", errors, "adapter.automation")
    log_subsystem = require_string(automation, "logSubsystem", errors, "adapter.automation")

    raw_ax = require_bool(privacy, "rawAccessibilityTrees", errors, "adapter.privacy")
    redact = require_bool(privacy, "redactSecrets", errors, "adapter.privacy")
    screenshots = require_string(privacy, "screenshots", errors, "adapter.privacy")
    if raw_ax:
        errors.append("adapter.privacy.rawAccessibilityTrees must be false")
    if not redact:
        errors.append("adapter.privacy.redactSecrets must be true")
    if screenshots and screenshots not in {"none", "sterile-only"}:
        errors.append("adapter.privacy.screenshots must be none or sterile-only")

    simulator_destination = ""
    if platform_name == "ios":
        simulator_destination = require_string(platform_config, "simulatorDestination", errors, "adapter.platforms.ios")

    receipt_path = automation.get("fixtureReceiptPath") or "artifacts/fixture-ui-smoke/fixture-ui-smoke.receipt.json"
    if not isinstance(receipt_path, str) or not receipt_path:
        errors.append("adapter.automation.fixtureReceiptPath must be a non-empty string when present")
        receipt_path = ""
    elif receipt_path:
        reject_unsafe_relative_path(receipt_path, "adapter.automation.fixtureReceiptPath", errors)

    allowed_globs = automation.get("allowedArtifactGlobs") or [receipt_path]
    if not isinstance(allowed_globs, list) or not all(isinstance(item, str) and item for item in allowed_globs):
        errors.append("adapter.automation.allowedArtifactGlobs must be a list of non-empty strings")
        allowed_globs = []
    else:
        allowed_evidence = automation.get("allowedEvidence") or []
        for glob in allowed_globs:
            reject_unsafe_relative_path(glob, "adapter.automation.allowedArtifactGlobs", errors)
            if looks_like_image_path(glob):
                if screenshots != "sterile-only":
                    errors.append("adapter.automation.allowedArtifactGlobs must not include image globs unless privacy.screenshots is sterile-only")
                if "sterile-screenshots" not in allowed_evidence:
                    errors.append("adapter.automation.allowedArtifactGlobs must not include image globs unless automation.allowedEvidence includes sterile-screenshots")

    artifact_paths = list(dict.fromkeys([receipt_path, *allowed_globs] if receipt_path else allowed_globs))
    return (
        {
            "platform": platform_name,
            "fixtureBundleIdentifier": fixture_bundle,
            "fixtureSmokeCommand": fixture_command,
            "logSubsystem": log_subsystem,
            "receiptPath": receipt_path,
            "artifactPaths": artifact_paths,
            "simulatorDestination": simulator_destination,
            "physical_device_actions": False,
        },
        errors,
    )


def build_ios_physical_device_plan(adapter: dict[str, Any], *, mode: str = "readiness") -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    if mode not in {*IOS_PHYSICAL_DEVICE_MODES, "receipt"}:
        errors.append("mode must be readiness, smoke, interaction, visual, accessibility, wda, or receipt")

    platforms = require_object(adapter, "platforms", errors, "adapter")
    ios_config = platforms.get("ios") if isinstance(platforms.get("ios"), dict) else {}
    if not ios_config:
        errors.append("adapter.platforms.ios must be configured for physical-device automation")
        ios_config = {}

    physical = require_object(adapter, "physicalDevice", errors, "adapter")
    privacy = require_object(adapter, "privacy", errors, "adapter")

    device_alias = physical.get("deviceAlias") or "preview-iphone"
    if not isinstance(device_alias, str) or not device_alias:
        errors.append("adapter.physicalDevice.deviceAlias must be a non-empty string when present")
        device_alias = ""
    elif not SAFE_ID_RE.fullmatch(device_alias):
        errors.append("adapter.physicalDevice.deviceAlias must be a sanitized identifier")

    device_name = require_string(ios_config, "physicalDeviceName", errors, "adapter.platforms.ios")
    bundle_identifier = require_string(ios_config, "bundleIdentifier", errors, "adapter.platforms.ios")

    readiness_command = physical.get("readinessCommand")
    smoke_command = physical.get("smokeCommand")
    interaction_command = physical.get("interactionCommand")
    visual_command = physical.get("visualCommand")
    accessibility_command = physical.get("accessibilityCommand")
    wda_command = physical.get("wdaCommand")
    matrix_command = physical.get("matrixCommand")
    command = ""
    command_field = {
        "readiness": "readinessCommand",
        "smoke": "smokeCommand",
        "interaction": "interactionCommand",
        "visual": "visualCommand",
        "accessibility": "accessibilityCommand",
        "wda": "wdaCommand",
        "matrix": "matrixCommand",
    }.get(mode, "readinessCommand")
    if mode == "readiness":
        command = require_string(physical, "readinessCommand", errors, "adapter.physicalDevice")
    elif mode == "smoke":
        command = require_string(physical, "smokeCommand", errors, "adapter.physicalDevice")
    elif mode == "interaction":
        command = require_string(physical, "interactionCommand", errors, "adapter.physicalDevice")
    elif mode == "visual":
        command = require_string(physical, "visualCommand", errors, "adapter.physicalDevice")
    elif mode == "accessibility":
        command = require_string(physical, "accessibilityCommand", errors, "adapter.physicalDevice")
    elif mode == "wda":
        command = require_string(physical, "wdaCommand", errors, "adapter.physicalDevice")
    elif mode == "matrix":
        command = require_string(physical, "matrixCommand", errors, "adapter.physicalDevice")
        device_test = adapter.get("deviceTest") if isinstance(adapter.get("deviceTest"), dict) else {}
        ios_device_test = device_test.get("ios") if isinstance(device_test.get("ios"), dict) else {}
        if not isinstance(ios_device_test.get("matrix"), dict):
            errors.append("adapter.deviceTest.ios.matrix is required for matrix physical-device proof")
    else:
        command = readiness_command if isinstance(readiness_command, str) else ""
        command_field = "readinessCommand"

    for key, value in (
        ("readinessCommand", readiness_command),
        ("smokeCommand", smoke_command),
        ("interactionCommand", interaction_command),
        ("visualCommand", visual_command),
        ("accessibilityCommand", accessibility_command),
        ("wdaCommand", wda_command),
        ("matrixCommand", matrix_command),
    ):
        if value is not None and (not isinstance(value, str) or not value):
            errors.append(f"adapter.physicalDevice.{key} must be a non-empty string when present")
    if mode == "wda" and physical.get("wdaOptIn") is not True:
        errors.append("adapter.physicalDevice.wdaOptIn must be true for WDA physical-device proof")

    raw_ax = require_bool(privacy, "rawAccessibilityTrees", errors, "adapter.privacy")
    redact = require_bool(privacy, "redactSecrets", errors, "adapter.privacy")
    screenshots = require_string(privacy, "screenshots", errors, "adapter.privacy")
    if raw_ax:
        errors.append("adapter.privacy.rawAccessibilityTrees must be false")
    if not redact:
        errors.append("adapter.privacy.redactSecrets must be true")
    if screenshots and screenshots not in {"none", "sterile-only"}:
        errors.append("adapter.privacy.screenshots must be none or sterile-only")
    if mode == "visual" and screenshots != "sterile-only":
        errors.append("adapter.privacy.screenshots must be sterile-only for visual physical-device proof")

    receipt_path = physical.get("receiptPath") or "artifacts/ios-physical-device/ios-physical-device.receipt.json"
    if not isinstance(receipt_path, str) or not receipt_path:
        errors.append("adapter.physicalDevice.receiptPath must be a non-empty string when present")
        receipt_path = ""
    elif receipt_path:
        reject_unsafe_relative_path(receipt_path, "adapter.physicalDevice.receiptPath", errors)

    allowed_globs = physical.get("allowedArtifactGlobs") or [receipt_path]
    if not isinstance(allowed_globs, list) or not all(isinstance(item, str) and item for item in allowed_globs):
        errors.append("adapter.physicalDevice.allowedArtifactGlobs must be a list of non-empty strings")
        allowed_globs = []
    else:
        allowed_evidence = physical.get("allowedEvidence") or []
        for glob in allowed_globs:
            reject_unsafe_relative_path(glob, "adapter.physicalDevice.allowedArtifactGlobs", errors)
            if looks_like_image_path(glob):
                if screenshots != "sterile-only":
                    errors.append("adapter.physicalDevice.allowedArtifactGlobs must not include image globs unless privacy.screenshots is sterile-only")
                if "sterile-screenshots" not in allowed_evidence:
                    errors.append("adapter.physicalDevice.allowedArtifactGlobs must not include image globs unless physicalDevice.allowedEvidence includes sterile-screenshots")
        if mode == "visual" and "sterile-screenshots" not in allowed_evidence:
            errors.append("adapter.physicalDevice.allowedEvidence must include sterile-screenshots for visual physical-device proof")
        if mode == "accessibility" and "accessibility-assertions" not in allowed_evidence:
            errors.append("adapter.physicalDevice.allowedEvidence must include accessibility-assertions for accessibility physical-device proof")
        if mode == "wda" and "wda-session-assertions" not in allowed_evidence:
            errors.append("adapter.physicalDevice.allowedEvidence must include wda-session-assertions for WDA physical-device proof")
        if mode == "matrix" and "matrix-coverage" not in allowed_evidence:
            errors.append("adapter.physicalDevice.allowedEvidence must include matrix-coverage for matrix physical-device proof")

    private_env = validate_private_env(physical.get("privateEnv") or {}, errors, "adapter.physicalDevice.privateEnv")
    artifact_paths = list(dict.fromkeys([receipt_path, *allowed_globs] if receipt_path else allowed_globs))
    return (
        {
            "platform": "ios",
            "mode": mode,
            "commandField": command_field,
            "command": command,
            "deviceAlias": device_alias,
            "physicalDeviceName": device_name,
            "bundleIdentifier": bundle_identifier,
            "receiptPath": receipt_path,
            "artifactPaths": artifact_paths,
            "privateEnv": private_env,
            "physical_device_actions": mode in IOS_PHYSICAL_DEVICE_MODES,
        },
        errors,
    )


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

    device_name = require_string(ios_config, "physicalDeviceName", errors, "adapter.platforms.ios")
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

    private_env = validate_private_env(physical.get("privateEnv") or {}, errors, "adapter.physicalDevice.privateEnv")
    return (
        {
            "platform": "ios",
            "command": command,
            "commandField": "labHealthCommand",
            "deviceAlias": device_alias,
            "physicalDeviceName": device_name,
            "receiptPath": receipt_path,
            "artifactPaths": [receipt_path] if receipt_path else [],
            "privateEnv": private_env,
            "physical_device_actions": True,
        },
        errors,
    )


def write_github_output(path: Path, plan: dict[str, Any]) -> None:
    artifact_paths = plan.get("artifactPaths") or []
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"receipt_path={plan.get('receiptPath', '')}\n")
        handle.write(f"platform={plan.get('platform', '')}\n")
        handle.write(f"simulator_destination={plan.get('simulatorDestination', '')}\n")
        handle.write("artifact_paths<<EOF\n")
        handle.write("\n".join(str(item) for item in artifact_paths))
        handle.write("\nEOF\n")


def write_physical_github_output(path: Path, plan: dict[str, Any]) -> None:
    artifact_paths = plan.get("artifactPaths") or []
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"receipt_path={plan.get('receiptPath', '')}\n")
        handle.write(f"mode={plan.get('mode', '')}\n")
        handle.write("artifact_paths<<EOF\n")
        handle.write("\n".join(str(item) for item in artifact_paths))
        handle.write("\nEOF\n")


def command_prepare_fixture_ui_smoke(args: argparse.Namespace) -> int:
    if args.approval is not None and args.approval != "fixture-ui-smoke":
        message = "approval must exactly equal fixture-ui-smoke"
        if args.json:
            emit_json({"ok": False, "errors": [message]})
        else:
            eprint(f"error: {message}")
        return 1

    adapter_path = Path(args.adapter).expanduser().resolve()
    adapter, errors = load_and_validate_adapter(adapter_path)
    plan: dict[str, Any] = {}
    if adapter is not None:
        plan, plan_errors = build_fixture_ui_smoke_plan(adapter, platform_name=args.platform)
        errors.extend(plan_errors)

    if errors:
        if args.json:
            emit_json({"ok": False, "path": str(adapter_path), "errors": errors})
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1

    assert adapter is not None
    script_path = Path(args.script).expanduser().resolve()
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_lines = [
        "#!/bin/bash",
        "set -euo pipefail",
        f"export AAK_FIXTURE_PLATFORM={shlex.quote(str(plan['platform']))}",
        f"export AAK_FIXTURE_RECEIPT_PATH={shlex.quote(str(plan['receiptPath']))}",
        f"export AAK_FIXTURE_BUNDLE_ID={shlex.quote(str(plan['fixtureBundleIdentifier']))}",
        f"export AAK_FIXTURE_LOG_SUBSYSTEM={shlex.quote(str(plan['logSubsystem']))}",
        str(plan["fixtureSmokeCommand"]),
        "",
    ]
    if plan.get("simulatorDestination"):
        script_lines.insert(5, f"export AAK_FIXTURE_SIMULATOR_DESTINATION={shlex.quote(str(plan['simulatorDestination']))}")
    script_path.write_text(
        "\n".join(script_lines),
        encoding="utf-8",
    )
    script_path.chmod(0o700)
    plan["scriptPath"] = str(script_path)

    if args.github_output:
        write_github_output(Path(args.github_output).expanduser().resolve(), plan)

    if args.json:
        emit_json({
            "ok": True,
            "path": str(adapter_path),
            "plan": {
                "artifactCount": len(plan.get("artifactPaths") or []),
                "platform": plan.get("platform"),
                "physical_device_actions": False,
                "receiptPathConfigured": bool(plan.get("receiptPath")),
                "simulatorDestinationConfigured": bool(plan.get("simulatorDestination")),
            },
        })
    else:
        print(f"prepared fixture UI smoke command: {script_path}")
    return 0


def command_prepare_ios_physical_device(args: argparse.Namespace) -> int:
    if args.approval != "ios-physical-device":
        message = "approval must exactly equal ios-physical-device"
        if args.json:
            emit_json({"ok": False, "errors": [message]})
        else:
            eprint(f"error: {message}")
        return 1
    if not args.approval_ref:
        message = "--approval-ref is required for physical-device preparation"
        if args.json:
            emit_json({"ok": False, "errors": [message]})
        else:
            eprint(f"error: {message}")
        return 1
    if not SAFE_ID_RE.fullmatch(args.approval_ref):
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
        plan, plan_errors = build_ios_physical_device_plan(adapter, mode=args.mode)
        errors.extend(plan_errors)

    if errors:
        if args.json:
            emit_json({"ok": False, "path": str(adapter_path), "errors": errors})
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1

    assert adapter is not None
    script_path = Path(args.script).expanduser().resolve()
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_lines = [
        "#!/bin/bash",
        "set -euo pipefail",
        f"export AAK_PHYSICAL_MODE={shlex.quote(str(plan['mode']))}",
        f"export AAK_PHYSICAL_DEVICE_ALIAS={shlex.quote(str(plan['deviceAlias']))}",
        f"export AAK_PHYSICAL_DEVICE_NAME={shlex.quote(str(plan['physicalDeviceName']))}",
        f"export AAK_PHYSICAL_BUNDLE_ID={shlex.quote(str(plan['bundleIdentifier']))}",
        f"export AAK_PHYSICAL_RECEIPT_PATH={shlex.quote(str(plan['receiptPath']))}",
        f"export AAK_PHYSICAL_APPROVAL_REF={shlex.quote(args.approval_ref)}",
        *render_shell_env_exports(plan.get("privateEnv") or {}),
        str(plan["command"]),
        "",
    ]
    script_path.write_text("\n".join(script_lines), encoding="utf-8")
    script_path.chmod(0o700)
    plan["scriptPath"] = str(script_path)

    if args.github_output:
        write_physical_github_output(Path(args.github_output).expanduser().resolve(), plan)

    if args.json:
        emit_json({
            "ok": True,
            "path": str(adapter_path),
            "plan": {
                "artifactCount": len(plan.get("artifactPaths") or []),
                "mode": plan.get("mode"),
                "commandField": plan.get("commandField"),
                "deviceAlias": plan.get("deviceAlias"),
                "physical_device_actions": True,
                "receiptPathConfigured": bool(plan.get("receiptPath")),
            },
        })
    else:
        print(f"prepared iOS physical-device command: {script_path}")
    return 0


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
        f"export AAK_LAB_HEALTH_DEVICE_NAME={shlex.quote(str(plan['physicalDeviceName']))}",
        f"export AAK_LAB_HEALTH_RECEIPT_PATH={shlex.quote(str(plan['receiptPath']))}",
        f"export AAK_LAB_HEALTH_APPROVAL_REF={shlex.quote(args.approval_ref)}",
        *render_shell_env_exports(plan.get("privateEnv") or {}),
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


def command_validate_ios_physical_device_adapter(args: argparse.Namespace) -> int:
    message = (
        "iOS physical-device adapter contract failed; refresh the private adapter secret "
        "or checked-in adapter before dispatching this lane"
    )
    adapter_path = Path(args.adapter).expanduser().resolve()
    adapter, errors = load_and_validate_adapter(adapter_path)
    errors = sanitize_adapter_file_errors(errors)
    plan: dict[str, Any] = {}
    if adapter is not None:
        plan, plan_errors = build_ios_physical_device_plan(adapter, mode=args.mode)
        errors.extend(plan_errors)

    if errors:
        eprint(message)
        if args.json:
            emit_json({"ok": False, "message": message, "errors": errors})
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 1

    if args.json:
        emit_json({
            "ok": True,
            "mode": plan.get("mode"),
            "deviceAlias": plan.get("deviceAlias"),
            "commandField": plan.get("commandField"),
            "receiptPathConfigured": bool(plan.get("receiptPath")),
            "artifactCount": len(plan.get("artifactPaths") or []),
        })
    else:
        print(f"valid iOS physical-device adapter: {plan.get('deviceAlias')}")
    return 0


def command_validate_ios_device_lab_health_adapter(args: argparse.Namespace) -> int:
    message = (
        "iOS device-lab health adapter contract failed; refresh the private adapter secret "
        "or checked-in adapter before dispatching this lane"
    )
    adapter_path = Path(args.adapter).expanduser().resolve()
    adapter, errors = load_and_validate_adapter(adapter_path)
    errors = sanitize_adapter_file_errors(errors)
    plan: dict[str, Any] = {}
    if adapter is not None:
        plan, plan_errors = build_ios_device_lab_health_plan(adapter)
        errors.extend(plan_errors)

    if errors:
        eprint(message)
        if args.json:
            emit_json({"ok": False, "message": message, "errors": sanitize_adapter_file_errors(errors)})
        else:
            for error in sanitize_adapter_file_errors(errors):
                eprint(f"error: {error}")
        return 1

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


def iter_repo_files(repo: Path) -> list[Path]:
    files: list[Path] = []
    for path in repo.rglob("*"):
        if any(part in IGNORED_DIRS for part in path.relative_to(repo).parts):
            continue
        if path.is_file():
            files.append(path)
    return files


def relative_paths(paths: list[Path], repo: Path) -> list[str]:
    return sorted(str(path.relative_to(repo)) for path in paths)


def inspect_repo(repo: Path, adapter_path: Path | None) -> dict[str, Any]:
    files = iter_repo_files(repo)
    workflows = [path for path in files if path.parts[-3:-1] == (".github", "workflows")]
    scripts = [path for path in files if len(path.relative_to(repo).parts) >= 2 and path.relative_to(repo).parts[0] == "scripts"]
    test_paths = [
        path
        for path in files
        if any("test" in part.lower() or "uitest" in part.lower() for part in path.relative_to(repo).parts)
    ]

    project_files = [path for path in files if path.name.endswith((".xcodeproj", ".xcworkspace"))]
    project_dirs = [
        path
        for path in repo.rglob("*")
        if not any(part in IGNORED_DIRS for part in path.relative_to(repo).parts)
        and path.is_dir()
        and path.name.endswith((".xcodeproj", ".xcworkspace"))
    ]

    adapter_summary: dict[str, Any] | None = None
    adapter_errors: list[str] = []
    if adapter_path is not None:
        adapter, adapter_errors = load_and_validate_adapter(adapter_path)
        if adapter is not None:
            adapter_summary = summarize_adapter(adapter)

    return {
        "ok": not adapter_errors,
        "timestamp": now_iso(),
        "repo": str(repo),
        "xcode_projects": sorted(
            {str(path.relative_to(repo)) for path in project_dirs + project_files}
        ),
        "xcodegen": (repo / "project.yml").is_file(),
        "swift_package": (repo / "Package.swift").is_file(),
        "makefile": any((repo / name).is_file() for name in ("Makefile", "makefile")),
        "workflow_files": relative_paths(workflows, repo),
        "script_files": relative_paths(scripts, repo),
        "test_files": relative_paths(test_paths[:100], repo),
        "adapter": adapter_summary,
        "adapter_errors": adapter_errors,
        "recommended_next_track": recommend_track(project_dirs + project_files, workflows, scripts, test_paths),
    }


def recommend_track(
    project_paths: list[Path],
    workflows: list[Path],
    scripts: list[Path],
    test_paths: list[Path],
) -> str:
    if not project_paths:
        return "add adapter and project/workspace discovery"
    if not workflows:
        return "render CI workflow templates"
    if not test_paths:
        return "add result-bundle test coverage"
    if not scripts:
        return "add repo-native command wrappers"
    return "audit proof quality and dry-run adapter fit"


def command_inspect(args: argparse.Namespace) -> int:
    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        eprint(f"error: repo not found: {repo}")
        return 66
    adapter_path = Path(args.adapter).expanduser().resolve() if args.adapter else None
    payload = inspect_repo(repo, adapter_path)
    if args.json:
        emit_json(payload)
    else:
        print(f"repo: {payload['repo']}")
        print(f"xcode projects: {len(payload['xcode_projects'])}")
        print(f"workflow files: {len(payload['workflow_files'])}")
        print(f"script files: {len(payload['script_files'])}")
        print(f"test files: {len(payload['test_files'])}")
        print(f"recommended next track: {payload['recommended_next_track']}")
        if payload["adapter_errors"]:
            for error in payload["adapter_errors"]:
                eprint(f"adapter error: {error}")
    return 0 if payload["ok"] else 1


def render_github_env_value(value: str) -> str:
    stripped = value.strip()
    if stripped.startswith("${{") and stripped.endswith("}}"):
        return stripped
    return json.dumps(value)


def resolve_local_private_env(private_env: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    resolved: dict[str, str] = {}
    errors: list[str] = []
    for key in sorted(private_env):
        value = private_env[key]
        match = GITHUB_ENV_EXPRESSION_RE.fullmatch(value)
        if match:
            local_name = match.group(1)
            if local_name not in os.environ:
                errors.append(
                    "adapter.physicalDevice.privateEnv contains unresolved GitHub expressions for local --run-private"
                )
                continue
            resolved[key] = os.environ[local_name]
        else:
            resolved[key] = value
    return resolved, errors


def render_github_env_block(private_env: dict[str, str], *, indent: str = "        ") -> str:
    if not private_env:
        return ""
    lines = [f"{indent}env:"]
    for key in sorted(private_env):
        lines.append(f"{indent}  {key}: {render_github_env_value(private_env[key])}")
    return "\n".join(lines) + "\n"


def ios_device_test_dispatch_modes(adapter: dict[str, Any]) -> list[str]:
    device_test = adapter.get("deviceTest")
    if not isinstance(device_test, dict):
        return ["readiness", "smoke", "interaction"]
    ios = device_test.get("ios")
    if not isinstance(ios, dict):
        return ["readiness", "smoke", "interaction"]
    ladder = ios.get("ladder")
    if not isinstance(ladder, list):
        return ["readiness", "smoke", "interaction"]

    modes: list[str] = []
    for rung in ladder:
        if not isinstance(rung, dict):
            continue
        mode = rung.get("mode")
        if (
            rung.get("status") == "executable"
            and rung.get("backend") == "physicalDevice"
            and isinstance(mode, str)
            and mode in IOS_DEVICE_TEST_EXECUTABLE_RUNGS
            and mode not in modes
        ):
            modes.append(mode)
    return modes or ["readiness"]


def render_text(template_name: str, text: str, adapter: dict[str, Any]) -> str:
    ci = adapter.get("ci") or {}
    macos_runner = ci.get("macosRunner") or "macos-15"
    macos_runner_labels = ci.get("macosRunnerLabels") or ["self-hosted", "macOS", "apple-agent-kit"]
    if not isinstance(macos_runner_labels, list) or not all(isinstance(item, str) for item in macos_runner_labels):
        macos_runner_labels = ["self-hosted", "macOS", "apple-agent-kit"]
    physical_labels = ci.get("physicalRunnerLabels") or ["self-hosted", "macOS", "ios-physical"]
    if not isinstance(physical_labels, list) or not all(isinstance(item, str) for item in physical_labels):
        physical_labels = ["self-hosted", "macOS", "ios-physical"]
    apple_agent_kit_ref = ci.get("appleAgentKitRef") if isinstance(ci.get("appleAgentKitRef"), str) else ""

    if template_name == "macos-ci.yml":
        text = text.replace("runs-on: macos-15", f"runs-on: {macos_runner}")
    if template_name in {"ios-simulator-ci.yml", "ios-ci-eligibility.yml", "ios-simulator-fixture-ui-smoke.yml"}:
        text = text.replace("runs-on: macos-15", f"runs-on: {macos_runner}")
    if template_name == "ios-physical-device.yml":
        label_text = "[" + ", ".join(physical_labels) + "]"
        text = re.sub(r"runs-on: \[[^\n]+\]", f"runs-on: {label_text}", text)
        dispatch_modes = ios_device_test_dispatch_modes(adapter)
        mode_text = "[" + ", ".join(dispatch_modes) + "]"
        text = text.replace("        default: readiness\n        type: choice\n", f"        default: {dispatch_modes[0]}\n        type: choice\n")
        text = re.sub(r"options: \[[^\n]+\]", f"options: {mode_text}", text)
        if SHA_RE.fullmatch(apple_agent_kit_ref):
            text = text.replace("ref: 0000000000000000000000000000000000000000", f"ref: {apple_agent_kit_ref}")
        plan, plan_errors = build_ios_physical_device_plan(adapter, mode="receipt")
        if not plan_errors:
            text = text.replace("        # AAK_PRIVATE_ENV\n", render_github_env_block(plan.get("privateEnv") or {}))
        else:
            text = text.replace("        # AAK_PRIVATE_ENV\n", "")
    if template_name == "ios-device-lab-health.yml":
        label_text = "[" + ", ".join(physical_labels) + "]"
        text = re.sub(r"runs-on: \[[^\n]+\]", f"runs-on: {label_text}", text)
        if SHA_RE.fullmatch(apple_agent_kit_ref):
            text = text.replace("ref: 0000000000000000000000000000000000000000", f"ref: {apple_agent_kit_ref}")
        _plan, plan_errors = build_ios_device_lab_health_plan(adapter)
        physical = adapter.get("physicalDevice") if isinstance(adapter.get("physicalDevice"), dict) else {}
        private_env = physical.get("privateEnv") if isinstance(physical.get("privateEnv"), dict) else {}
        if not plan_errors:
            text = text.replace("        # AAK_PRIVATE_ENV\n", render_github_env_block(private_env))
        else:
            text = text.replace("        # AAK_PRIVATE_ENV\n", "")
    if template_name in {"macos-runner-health.yml", "macos-ci-eligibility.yml", "macos-fixture-ui-smoke.yml"}:
        label_text = "[" + ", ".join(macos_runner_labels) + "]"
        text = re.sub(r"runs-on: \[[^\n]+\]", f"runs-on: {label_text}", text)
    return text


def command_render_workflows(args: argparse.Namespace) -> int:
    adapter_path = Path(args.adapter).expanduser().resolve()
    adapter, errors = load_and_validate_adapter(adapter_path)
    if errors:
        for error in errors:
            eprint(f"error: {error}")
        return 1
    assert adapter is not None

    output = Path(args.output).expanduser().resolve()
    if output.exists() and any(output.iterdir()) and not args.force:
        eprint(f"error: output directory is not empty: {output} (use --force)")
        return 73
    output.mkdir(parents=True, exist_ok=True)

    rendered: list[str] = []
    for template in sorted(TEMPLATE_DIR.glob("*.yml")):
        destination = output / template.name
        destination.write_text(render_text(template.name, template.read_text(encoding="utf-8"), adapter), encoding="utf-8")
        rendered.append(str(destination))

    receipt = {
        "ok": True,
        "timestamp": now_iso(),
        "adapter": summarize_adapter(adapter),
        "template_dir": str(TEMPLATE_DIR),
        "output": str(output),
        "rendered": rendered,
        "dry_run": True,
        "physical_device_actions": False,
    }
    (output / "render-receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    emit_json(receipt)
    return 0


def assert_ios_physical_lab_health_preflight_workflow(
    physical_workflow_text: str,
    lab_health_workflow_text: str,
    *,
    expected_ref: str | None = None,
    private_env_keys: list[str] | None = None,
) -> tuple[dict[str, bool], list[str]]:
    errors: list[str] = []
    ref_expected = bool(expected_ref and SHA_RE.fullmatch(expected_ref))
    assertions: dict[str, bool] = {
        "aakRefPinned": not ref_expected
        or (f"ref: {expected_ref}" in physical_workflow_text and f"ref: {expected_ref}" in lab_health_workflow_text),
        "requireLabHealthInput": "require_lab_health:" in physical_workflow_text and "default: true" in physical_workflow_text,
        "labAdapterValidationPresent": "validate-ios-device-lab-health-adapter" in physical_workflow_text,
        "labReceiptValidationPresent": "validate-ios-device-lab-health-receipt" in physical_workflow_text,
        "labSuccessAssertionPresent": "Require iOS device-lab health success" in physical_workflow_text
        and "iOS device-lab health receipt result must be succeeded before physical-device command preparation" in physical_workflow_text,
        "sameApprovalRefInRenderedWorkflow": physical_workflow_text.count('--approval-ref "$AAK_DISPATCH_APPROVAL_REF"') >= 3,
    }

    validate_lab_index = physical_workflow_text.find("Validate iOS device-lab health receipt")
    require_lab_success_index = physical_workflow_text.find("Require iOS device-lab health success")
    prepare_physical_index = physical_workflow_text.find("Prepare iOS physical-device command")
    assertions["labValidationBeforePhysicalPrepare"] = (
        validate_lab_index >= 0 and prepare_physical_index >= 0 and validate_lab_index < prepare_physical_index
    )
    assertions["labSuccessBeforePhysicalPrepare"] = (
        require_lab_success_index >= 0 and prepare_physical_index >= 0 and require_lab_success_index < prepare_physical_index
    )

    run_lab_index = physical_workflow_text.find("Run iOS device-lab health command")
    run_physical_index = physical_workflow_text.find("Run iOS physical-device command")
    validate_physical_index = physical_workflow_text.find("Validate iOS physical-device receipt")
    private_env_keys = private_env_keys or []
    private_env_scoped = True
    for key in private_env_keys:
        private_env_matches = [
            match.start()
            for match in re.finditer(
                re.escape(f"{key}: "),
                physical_workflow_text,
            )
        ]
        private_env_scoped = private_env_scoped and (
            len(private_env_matches) == 2
            and any(run_lab_index < index < validate_lab_index for index in private_env_matches)
            and any(run_physical_index < index < validate_physical_index for index in private_env_matches)
            and all(
                run_lab_index < index < validate_lab_index
                or run_physical_index < index < validate_physical_index
                for index in private_env_matches
            )
        )
    assertions["privateEnvScopedToCommandSteps"] = private_env_scoped

    labels = {
        "aakRefPinned": "rendered workflows must pin ci.appleAgentKitRef",
        "requireLabHealthInput": "physical workflow must expose default-on require_lab_health",
        "labAdapterValidationPresent": "physical workflow must validate the lab-health adapter",
        "labReceiptValidationPresent": "physical workflow must validate the lab-health receipt",
        "labSuccessAssertionPresent": "physical workflow must require a succeeded lab-health receipt",
        "sameApprovalRefInRenderedWorkflow": "physical workflow must reuse the dispatch approval reference for lab-health and physical validation",
        "labValidationBeforePhysicalPrepare": "physical workflow must validate lab-health before physical command preparation",
        "labSuccessBeforePhysicalPrepare": "physical workflow must require lab-health success before physical command preparation",
        "privateEnvScopedToCommandSteps": "private environment must be scoped to private command steps only",
    }
    for key, value in assertions.items():
        if not value:
            errors.append(labels[key])
    return assertions, errors


def render_workflows_to_directory(adapter: dict[str, Any], output: Path, *, force: bool = False) -> list[Path]:
    if output.exists() and any(output.iterdir()) and not force:
        raise FileExistsError(f"output directory is not empty: {output} (use --force)")
    output.mkdir(parents=True, exist_ok=True)
    rendered: list[Path] = []
    for template in sorted(TEMPLATE_DIR.glob("*.yml")):
        destination = output / template.name
        destination.write_text(render_text(template.name, template.read_text(encoding="utf-8"), adapter), encoding="utf-8")
        rendered.append(destination)
    return rendered


def command_prove_ios_physical_adopter(args: argparse.Namespace) -> int:
    if args.run_private and not args.approval_ref:
        message = "--approval-ref is required with --run-private"
        if args.json:
            emit_json({"ok": False, "errors": [message]})
        else:
            eprint(f"error: {message}")
        return 1
    if args.approval_ref and not SAFE_ID_RE.fullmatch(args.approval_ref):
        message = "--approval-ref must be a sanitized identifier"
        if args.json:
            emit_json({"ok": False, "errors": [message]})
        else:
            eprint(f"error: {message}")
        return 1

    repo_path = Path(args.repo).expanduser().resolve()
    if not repo_path.is_dir():
        message = "adopter repo not found"
        if args.json:
            emit_json({"ok": False, "errors": [message]})
        else:
            eprint(f"error: {message}")
        return 66

    adapter_path = Path(args.adapter).expanduser().resolve()
    adapter, errors = load_and_validate_adapter(adapter_path)
    errors = sanitize_adapter_file_errors(errors)
    physical_plan: dict[str, Any] = {}
    lab_plan: dict[str, Any] = {}
    if adapter is not None:
        lab_plan, lab_errors = build_ios_device_lab_health_plan(adapter)
        physical_plan, physical_errors = build_ios_physical_device_plan(adapter, mode=args.mode)
        errors.extend(lab_errors)
        errors.extend(physical_errors)
    if errors:
        if args.json:
            emit_json({"ok": False, "errors": sanitize_adapter_file_errors(errors)})
        else:
            for error in sanitize_adapter_file_errors(errors):
                eprint(f"error: {error}")
        return 1
    assert adapter is not None

    output_context: tempfile.TemporaryDirectory[str] | None = None
    work_context: tempfile.TemporaryDirectory[str] | None = None
    try:
        if args.output:
            output = Path(args.output).expanduser().resolve()
            output_persisted = True
        else:
            output_context = tempfile.TemporaryDirectory(prefix="aak-adopter-render-")
            output = Path(output_context.name)
            output_persisted = False

        try:
            rendered = render_workflows_to_directory(adapter, output, force=args.force)
        except FileExistsError as exc:
            if args.json:
                emit_json({"ok": False, "errors": [str(exc)]})
            else:
                eprint(f"error: {exc}")
            return 73

        physical_workflow = output / "ios-physical-device.yml"
        lab_workflow = output / "ios-device-lab-health.yml"
        workflow_errors: list[str] = []
        if not physical_workflow.is_file():
            workflow_errors.append("rendered ios-physical-device.yml is missing")
            physical_text = ""
        else:
            physical_text = physical_workflow.read_text(encoding="utf-8")
        if not lab_workflow.is_file():
            workflow_errors.append("rendered ios-device-lab-health.yml is missing")
            lab_text = ""
        else:
            lab_text = lab_workflow.read_text(encoding="utf-8")

        ci = adapter.get("ci") if isinstance(adapter.get("ci"), dict) else {}
        kit_ref = ci.get("appleAgentKitRef") if isinstance(ci.get("appleAgentKitRef"), str) else None
        assertions, assertion_errors = assert_ios_physical_lab_health_preflight_workflow(
            physical_text,
            lab_text,
            expected_ref=kit_ref,
            private_env_keys=sorted((physical_plan.get("privateEnv") or {}).keys()),
        )
        workflow_errors.extend(assertion_errors)

        private_run: dict[str, Any] = {
            "requested": bool(args.run_private),
            "labHealthReceiptValidated": False,
            "labHealthSucceeded": False,
            "physicalReceiptValidated": False,
            "physicalSucceeded": False,
            "sameApprovalRef": bool(args.run_private),
            "privateEnvResolved": False,
        }
        command_results: list[dict[str, Any]] = []
        private_actions = False
        if args.run_private and workflow_errors:
            private_run["failedStep"] = "workflow-proof"
        elif args.run_private:
            resolved_private_env, private_env_errors = resolve_local_private_env(physical_plan.get("privateEnv") or {})
            private_run["privateEnvCount"] = len(physical_plan.get("privateEnv") or {})
            if private_env_errors:
                workflow_errors.extend(private_env_errors)
                private_run["failedStep"] = "resolve-private-env"
            else:
                private_run["privateEnvResolved"] = True
            private_actions = "failedStep" not in private_run
            if args.work_dir:
                work_dir = Path(args.work_dir).expanduser().resolve()
                work_dir.mkdir(parents=True, exist_ok=True)
                work_persisted = True
            else:
                work_context = tempfile.TemporaryDirectory(prefix="aak-adopter-proof-")
                work_dir = Path(work_context.name)
                work_persisted = False

            command_cwd = repo_path if args.command_cwd == "repo" else work_dir
            lab_script = work_dir / "ios-device-lab-health.sh"
            physical_script = work_dir / "ios-physical-device.sh"
            lab_receipt = command_cwd / str(lab_plan.get("receiptPath", ""))
            physical_receipt = command_cwd / str(physical_plan.get("receiptPath", ""))

            private_command_env = os.environ.copy()
            private_command_env.update(resolved_private_env)

            def run_private_step(
                name: str,
                command: list[str],
                cwd: Path,
                *,
                env: dict[str, str] | None = None,
            ) -> tuple[int, str, str]:
                completed = subprocess.run(command, cwd=cwd, env=env, check=False, capture_output=True, text=True)
                command_results.append({"name": name, "exitCode": completed.returncode})
                return completed.returncode, completed.stdout, completed.stderr

            private_steps = [
                (
                    "prepare-lab",
                    [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        "prepare-ios-device-lab-health",
                        "--adapter",
                        str(adapter_path),
                        "--script",
                        str(lab_script),
                        "--approval",
                        "ios-device-lab-health",
                        "--approval-ref",
                        str(args.approval_ref),
                        "--json",
                    ],
                    ROOT,
                ),
            ]
            if "failedStep" not in private_run:
                for name, command, cwd in private_steps:
                    code, _stdout, _stderr = run_private_step(name, command, cwd)
                    if code != 0:
                        private_run["failedStep"] = name
                        break
            if "failedStep" not in private_run:
                lab_receipt.unlink(missing_ok=True)
                command_results.append({"name": "reset-lab-receipt", "exitCode": 0})
                lab_command_code, _stdout, _stderr = run_private_step(
                    "run-lab",
                    ["bash", str(lab_script)],
                    command_cwd,
                    env=private_command_env,
                )
                validate_lab_code, _stdout, _stderr = run_private_step(
                    "validate-lab-receipt",
                    [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        "validate-ios-device-lab-health-receipt",
                        str(lab_receipt),
                        "--adapter",
                        str(adapter_path),
                        "--approval-ref",
                        str(args.approval_ref),
                        "--json",
                    ],
                    ROOT,
                )
                if validate_lab_code != 0:
                    private_run["failedStep"] = "validate-lab-receipt"
            if "failedStep" not in private_run:
                lab_receipt_data = json.loads(lab_receipt.read_text(encoding="utf-8"))
                private_run["labHealthReceiptValidated"] = True
                private_run["labHealthSucceeded"] = lab_receipt_data.get("result") == "succeeded"
                command_results.append({
                    "name": "assert-lab-succeeded",
                    "exitCode": 0 if private_run["labHealthSucceeded"] else 1,
                })
                if not private_run["labHealthSucceeded"]:
                    private_run["failedStep"] = "assert-lab-succeeded"
                elif lab_command_code != 0:
                    private_run["failedStep"] = "run-lab"
            if "failedStep" not in private_run:
                physical_steps = [
                    (
                        "prepare-physical",
                        [
                            sys.executable,
                            str(Path(__file__).resolve()),
                            "prepare-ios-physical-device",
                            "--adapter",
                            str(adapter_path),
                            "--script",
                            str(physical_script),
                            "--approval",
                            "ios-physical-device",
                            "--approval-ref",
                            str(args.approval_ref),
                            "--mode",
                            str(args.mode),
                            "--json",
                        ],
                        ROOT,
                    ),
                    ("run-physical", ["bash", str(physical_script)], command_cwd),
                    (
                        "validate-physical-receipt",
                        [
                            sys.executable,
                            str(Path(__file__).resolve()),
                            "validate-ios-physical-device-receipt",
                            str(physical_receipt),
                            "--adapter",
                            str(adapter_path),
                            "--mode",
                            str(args.mode),
                            "--approval-ref",
                            str(args.approval_ref),
                            "--verify-artifacts",
                            "--artifact-root",
                            str(command_cwd),
                            "--json",
                        ],
                        command_cwd,
                    ),
                ]
                for name, command, cwd in physical_steps[:1]:
                    code, _stdout, _stderr = run_private_step(name, command, cwd)
                    if code != 0:
                        private_run["failedStep"] = name
                        break
                if "failedStep" not in private_run:
                    physical_receipt.unlink(missing_ok=True)
                    command_results.append({"name": "reset-physical-receipt", "exitCode": 0})
                if "failedStep" not in private_run:
                    physical_command_code, _stdout, _stderr = run_private_step(
                        "run-physical",
                        ["bash", str(physical_script)],
                        command_cwd,
                        env=private_command_env,
                    )
                    validate_physical_name, validate_physical_command, validate_physical_cwd = physical_steps[2]
                    validate_physical_code, _stdout, _stderr = run_private_step(
                        validate_physical_name,
                        validate_physical_command,
                        validate_physical_cwd,
                    )
                    if validate_physical_code != 0:
                        private_run["failedStep"] = "validate-physical-receipt"
            if "failedStep" not in private_run:
                physical_receipt_data = json.loads(physical_receipt.read_text(encoding="utf-8"))
                private_run["physicalReceiptValidated"] = True
                private_run["physicalSucceeded"] = physical_receipt_data.get("result") == "succeeded"
                private_run["receiptClasses"] = ["ios-device-lab-health/v1", "ios-physical-device/v1"]
                if not private_run["physicalSucceeded"]:
                    private_run["failedStep"] = "assert-physical-succeeded"
                elif physical_command_code != 0:
                    private_run["failedStep"] = "run-physical"
            private_run["commandCwd"] = args.command_cwd
            private_run["workPersisted"] = work_persisted

        ok = not workflow_errors and (not args.run_private or ("failedStep" not in private_run and private_run["physicalSucceeded"]))
        payload = {
            "ok": ok,
            "mode": args.mode,
            "runPrivate": bool(args.run_private),
            "adopterRepoChecked": True,
            "renderedWorkflowCount": len(rendered),
            "outputPersisted": output_persisted,
            "workflowAssertions": assertions,
            "errors": workflow_errors,
            "privateRun": private_run,
            "commands": command_results,
            "physical_device_actions": private_actions,
        }
        if args.json:
            emit_json(payload)
        else:
            if ok:
                print("valid iOS physical adopter proof")
            else:
                for error in workflow_errors:
                    eprint(f"error: {error}")
                if args.run_private and "failedStep" in private_run:
                    eprint(f"error: private run failed at {private_run['failedStep']}")
        return 0 if ok else 1
    finally:
        if output_context is not None:
            output_context.cleanup()
        if work_context is not None:
            work_context.cleanup()


def run_command(command: list[str], timeout: int = 20) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        return 127, "", f"{command[0]} not found"
    except subprocess.TimeoutExpired as exc:
        return 124, exc.stdout or "", exc.stderr or "command timed out"
    return completed.returncode, completed.stdout, completed.stderr


XCRESULT_STATUS_PASS = {"pass", "passed", "success", "succeeded"}
XCRESULT_STATUS_FAIL = {"error", "errored", "fail", "failed", "failure", "cancelled", "canceled"}
XCRESULT_STATUS_SKIP = {"skip", "skipped", "not executed", "notrun", "not run"}


def iter_json_items(value: Any) -> list[tuple[str, Any]]:
    items: list[tuple[str, Any]] = []
    if isinstance(value, dict):
        for key, child in value.items():
            items.append((str(key), child))
            items.extend(iter_json_items(child))
    elif isinstance(value, list):
        for child in value:
            items.extend(iter_json_items(child))
    return items


def iter_json_objects(value: Any) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    if isinstance(value, dict):
        objects.append(value)
        for child in value.values():
            objects.extend(iter_json_objects(child))
    elif isinstance(value, list):
        for child in value:
            objects.extend(iter_json_objects(child))
    return objects


def direct_string_values(value: dict[str, Any]) -> list[str]:
    return [child for child in value.values() if isinstance(child, str)]


def first_int_for_keys(value: Any, keys: set[str]) -> int | None:
    lowered_keys = {key.lower() for key in keys}
    for key, child in iter_json_items(value):
        if key.lower() in lowered_keys and is_integer(child):
            return int(child)
    return None


def first_list_count_for_keys(value: Any, keys: set[str]) -> int | None:
    lowered_keys = {key.lower() for key in keys}
    for key, child in iter_json_items(value):
        if key.lower() in lowered_keys and isinstance(child, list):
            return len(child)
    return None


def first_status_for_keys(value: Any, keys: set[str]) -> str | None:
    lowered_keys = {key.lower() for key in keys}
    for key, child in iter_json_items(value):
        if key.lower() in lowered_keys and isinstance(child, str) and child.strip():
            return child.strip()
    return None


def status_values_for_keys(value: Any, keys: set[str]) -> list[str]:
    lowered_keys = {key.lower() for key in keys}
    return [
        child.strip()
        for key, child in iter_json_items(value)
        if key.lower() in lowered_keys and isinstance(child, str) and child.strip()
    ]


def direct_status_values_for_keys(value: dict[str, Any], keys: set[str]) -> list[str]:
    lowered_keys = {key.lower() for key in keys}
    return [
        child.strip()
        for key, child in value.items()
        if key.lower() in lowered_keys and isinstance(child, str) and child.strip()
    ]


def normalize_xcresult_test_identifier(value: str) -> str:
    value = value.strip()
    if value.endswith("()"):
        value = value[:-2]
    return value


def xcresult_identifier_tokens(value: str) -> list[str]:
    normalized = normalize_xcresult_test_identifier(value)
    return [
        normalize_xcresult_test_identifier(token)
        for token in re.split(r"[/.\s\[\]():]+", normalized)
        if token
    ]


def has_contiguous_token_sequence(needle: list[str], haystack: list[str]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    for index in range(0, len(haystack) - len(needle) + 1):
        if haystack[index:index + len(needle)] == needle:
            return True
    return False


def xcresult_test_name_matches(expected: str, value: str) -> bool:
    normalized_expected = normalize_xcresult_test_identifier(expected)
    normalized_value = normalize_xcresult_test_identifier(value)
    if normalized_value == normalized_expected:
        return True
    expected_tokens = xcresult_identifier_tokens(normalized_expected)
    value_tokens = xcresult_identifier_tokens(normalized_value)
    return has_contiguous_token_sequence(expected_tokens, value_tokens)


def json_string_values(value: Any) -> list[str]:
    strings: list[str] = []
    if isinstance(value, str):
        strings.append(value)
    elif isinstance(value, dict):
        for child in value.values():
            strings.extend(json_string_values(child))
    elif isinstance(value, list):
        for child in value:
            strings.extend(json_string_values(child))
    return strings


def load_xcresult_summary_json(path: Path) -> tuple[Any | None, list[str]]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, ["summary JSON not found"]
    except json.JSONDecodeError as exc:
        return None, [f"invalid summary JSON: {exc}"]
    except OSError as exc:
        return None, [f"could not read summary JSON: {exc}"]
    if not isinstance(value, (dict, list)):
        return None, ["summary JSON must contain an object or array"]
    return value, []


def load_xcresult_summary_from_bundle(path: Path, *, include_tests: bool = False) -> tuple[Any | None, list[str]]:
    if not path.exists():
        return None, ["xcresult bundle not found"]
    status, stdout, stderr = run_command(
        ["xcrun", "xcresulttool", "get", "test-results", "summary", "--path", str(path), "--compact"],
        timeout=30,
    )
    if status != 0 or not stdout.strip():
        return None, ["could not parse xcresult test summary"]
    try:
        value = json.loads(stdout)
    except json.JSONDecodeError as exc:
        return None, [f"invalid xcresulttool summary JSON: {exc}"]
    if not isinstance(value, (dict, list)):
        return None, ["xcresulttool summary must contain an object or array"]
    if not include_tests:
        return value, []

    tests_status, tests_stdout, tests_stderr = run_command(
        ["xcrun", "xcresulttool", "get", "test-results", "tests", "--path", str(path), "--compact"],
        timeout=30,
    )
    if tests_status != 0 or not tests_stdout.strip():
        return None, ["could not parse xcresult test list"]
    try:
        tests_value = json.loads(tests_stdout)
    except json.JSONDecodeError as exc:
        return None, [f"invalid xcresulttool tests JSON: {exc}"]
    if not isinstance(tests_value, (dict, list)):
        return None, ["xcresulttool tests output must contain an object or array"]
    return {"summary": value, "tests": tests_value}, []


def summarize_xcresult_assertions(summary: Any, expected_tests: list[str], require_success: bool) -> dict[str, Any]:
    failed_count = first_int_for_keys(summary, {"failedTests", "failedTestCount", "failureCount"})
    if failed_count is None:
        failed_count = first_list_count_for_keys(summary, {"failedTests", "testFailures", "failures"})
    passed_count = first_int_for_keys(summary, {"passedTests", "passedTestCount"})
    skipped_count = first_int_for_keys(summary, {"skippedTests", "skippedTestCount"})
    total_count = first_int_for_keys(summary, {"totalTests", "testCount", "totalTestCount"})
    expected_failure_count = first_int_for_keys(summary, {"expectedFailures", "expectedFailureCount"})
    result = first_status_for_keys(summary, {"result", "status", "testStatus"})
    status_values = status_values_for_keys(summary, {"result", "status", "testStatus"})
    lowered_result = result.lower() if result else None
    lowered_status_values = [value.lower() for value in status_values]
    strings = json_string_values(summary)
    objects = iter_json_objects(summary)
    expected: list[dict[str, Any]] = []
    for name in expected_tests:
        matching_objects = [
            item
            for item in objects
            if any(xcresult_test_name_matches(name, value) for value in direct_string_values(item))
        ]
        matching_statuses = [
            status
            for item in matching_objects
            for status in direct_status_values_for_keys(item, {"result", "status", "testStatus"})
        ]
        lowered_matching_statuses = [status.lower() for status in matching_statuses]
        expected.append({
            "name": name,
            "found": bool(matching_objects) or any(xcresult_test_name_matches(name, value) for value in strings),
            "passed": any(status in XCRESULT_STATUS_PASS for status in lowered_matching_statuses),
            "skipped": any(status in XCRESULT_STATUS_SKIP for status in lowered_matching_statuses),
        })

    errors: list[str] = []
    missing = [item["name"] for item in expected if not item["found"]]
    if missing:
        errors.append("expected tests not found: " + ", ".join(missing))

    if require_success:
        if failed_count is None and not lowered_status_values:
            errors.append("could not determine xcresult pass/fail status")
        if failed_count is not None and failed_count > 0:
            errors.append(f"xcresult reports failed tests: {failed_count}")
        failing_statuses = [
            value
            for value in lowered_status_values
            if value in XCRESULT_STATUS_FAIL or "fail" in value or "error" in value
        ]
        if failing_statuses:
            errors.append("xcresult contains failing test status")
        if lowered_result is not None and lowered_result not in XCRESULT_STATUS_PASS:
            if lowered_result in XCRESULT_STATUS_FAIL or "fail" in lowered_result or "error" in lowered_result:
                errors.append(f"xcresult status is not passing: {result}")
            else:
                errors.append(f"xcresult status is not recognized as passing: {result}")
        not_passing = [item["name"] for item in expected if item["found"] and not item["passed"]]
        skipped = [item["name"] for item in expected if item["skipped"]]
        if skipped:
            errors.append("expected tests were skipped: " + ", ".join(skipped))
        elif not_passing:
            errors.append("expected tests did not report passing status: " + ", ".join(not_passing))

    return {
        "ok": not errors,
        "result": result,
        "counts": {
            "passedTests": passed_count,
            "failedTests": failed_count,
            "skippedTests": skipped_count,
            "expectedFailures": expected_failure_count,
            "totalTests": total_count,
        },
        "assertions": {
            "requireSuccess": require_success,
            "expectedTests": expected,
            "inspectedStringValues": len(strings),
        },
        "errors": errors,
    }


def parse_destination_components(destination: str) -> dict[str, str]:
    components: dict[str, str] = {}
    for part in destination.split(","):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key and value:
            components[key] = value
    return components


def parse_available_simulators(output: str) -> list[dict[str, str]]:
    devices: list[dict[str, str]] = []
    current_runtime = "unknown"
    device_re = re.compile(r"^\s{4}(.+?) \(([A-Fa-f0-9-]{36})\) \(([^)]+)\)")
    for line in output.splitlines():
        if line.startswith("-- ") and line.endswith(" --"):
            current_runtime = line.strip("- ")
            continue
        match = device_re.match(line)
        if match:
            devices.append({
                "runtime": current_runtime,
                "name": match.group(1),
                "id": match.group(2).upper(),
                "state": match.group(3),
            })
    return devices


def summarize_simulator_destination(destination: str, simctl_output: str, simctl_status: int) -> dict[str, Any]:
    if not destination:
        return {
            "configured": False,
            "platform": "unconfigured",
            "nameConfigured": False,
            "idConfigured": False,
            "osConfigured": False,
            "available": False,
            "matchCount": 0,
            "availableRuntimeCount": 0,
            "availableDeviceCount": 0,
            "errors": [],
        }

    components = parse_destination_components(destination)
    platform_value = components.get("platform", "")
    name = components.get("name", "")
    simulator_id = components.get("id", "")
    os_value = components.get("OS", "")
    errors: list[str] = []

    if platform_value != "iOS Simulator":
        errors.append("destination.platform must be iOS Simulator")
    if not name and not simulator_id:
        errors.append("destination.name or destination.id is required")

    devices = parse_available_simulators(simctl_output) if simctl_status == 0 else []
    ios_devices = [device for device in devices if device["runtime"].startswith("iOS ")]
    runtimes = sorted({device["runtime"] for device in ios_devices})
    matches = [
        device
        for device in ios_devices
        if (
            (simulator_id and device["id"].upper() == simulator_id.upper())
            or (not simulator_id and device["name"] == name)
        )
        and (not os_value or os_value == "latest" or device["runtime"] == f"iOS {os_value}")
    ]

    return {
        "configured": bool(destination),
        "platform": platform_value if platform_value in {"iOS Simulator"} else "unsupported",
        "nameConfigured": bool(name),
        "idConfigured": bool(simulator_id),
        "osConfigured": bool(os_value),
        "available": bool(matches),
        "matchCount": len(matches),
        "availableRuntimeCount": len(runtimes),
        "availableDeviceCount": len(ios_devices),
        "errors": errors,
    }


def command_check_xcode(args: argparse.Namespace) -> int:
    payload: dict[str, Any] = {
        "ok": True,
        "timestamp": now_iso(),
        "host": platform.node(),
        "user": os.environ.get("USER") or "",
        "arch": platform.machine(),
        "tools": {
            "xcodebuild": shutil.which("xcodebuild") is not None,
            "xcrun": shutil.which("xcrun") is not None,
        },
        "physical_device_actions": False,
    }

    status, stdout, stderr = run_command(["sw_vers"])
    payload["macos"] = {"status": status, "output": stdout.strip(), "error": stderr.strip()}
    if status != 0:
        payload["ok"] = False

    status, stdout, stderr = run_command(["xcodebuild", "-version"])
    payload["xcode"] = {"status": status, "output": stdout.strip(), "error": stderr.strip()}
    if status != 0:
        payload["ok"] = False

    runtime_counts: dict[str, int] = {}
    simctl_stdout = ""
    simctl_status = 127
    if payload["tools"]["xcrun"]:
        status, stdout, stderr = run_command(["xcrun", "simctl", "list", "devices", "available"], timeout=30)
        simctl_stdout = stdout
        simctl_status = status
        current_runtime = "unknown"
        for line in stdout.splitlines():
            if line.startswith("-- ") and line.endswith(" --"):
                current_runtime = line.strip("- ")
                runtime_counts.setdefault(current_runtime, 0)
            elif line.startswith("    "):
                runtime_counts[current_runtime] = runtime_counts.get(current_runtime, 0) + 1
        payload["simulators"] = {
            "status": status,
            "runtime_device_counts": runtime_counts,
            "error": stderr.strip(),
        }
    else:
        payload["simulators"] = {"status": 127, "runtime_device_counts": {}, "error": "xcrun not found"}
        payload["ok"] = False

    if args.adapter:
        adapter_path = Path(args.adapter).expanduser().resolve()
        adapter, adapter_errors = load_and_validate_adapter(adapter_path)
        destination = ""
        if adapter_errors:
            payload["adapter"] = {"ok": False, "errors": adapter_errors}
            payload["ok"] = False
        elif args.platform != "ios":
            payload["adapter"] = {
                "ok": True,
                "platform": args.platform,
                "simulatorDestination": {"configured": False},
                "physical_device_actions": False,
            }
        else:
            assert adapter is not None
            platform_config = (adapter.get("platforms") or {}).get(args.platform)
            if isinstance(platform_config, dict):
                destination_value = platform_config.get("simulatorDestination")
                destination = destination_value if isinstance(destination_value, str) else ""
            destination_summary = summarize_simulator_destination(destination, simctl_stdout, simctl_status)
            payload["adapter"] = {
                "ok": not destination_summary["errors"],
                "platform": args.platform,
                "simulatorDestination": destination_summary,
                "physical_device_actions": False,
            }
            if destination_summary["errors"]:
                payload["ok"] = False
            if args.require_simulator_destination and not destination_summary["available"]:
                payload["ok"] = False

    if args.json:
        emit_json(payload)
    else:
        print("Apple Agent Kit Xcode environment")
        print(f"host={payload['host']}")
        print(f"user={payload['user']}")
        print(f"arch={payload['arch']}")
        print(payload["macos"]["output"])
        print(payload["xcode"]["output"] or payload["xcode"]["error"])
        print("simulator runtimes:")
        for runtime, count in sorted(runtime_counts.items()):
            print(f"  {runtime}: {count}")
        adapter_summary = payload.get("adapter")
        if isinstance(adapter_summary, dict) and isinstance(adapter_summary.get("simulatorDestination"), dict):
            destination_summary = adapter_summary["simulatorDestination"]
            print(
                "adapter simulator destination: "
                f"configured={destination_summary['configured']} available={destination_summary['available']} "
                f"matches={destination_summary['matchCount']}"
            )
    return 0 if payload["ok"] else 69


def command_summarize_xcresult(args: argparse.Namespace) -> int:
    path = Path(args.path).expanduser().resolve()
    if not path.exists():
        payload = {"ok": False, "path": str(path), "error": "xcresult bundle not found"}
        if args.json:
            emit_json(payload)
        else:
            eprint(f"error: {payload['error']}: {path}")
        return 66

    payload: dict[str, Any] = {
        "ok": True,
        "timestamp": now_iso(),
        "path": str(path),
        "summary": None,
        "coverage": None,
        "errors": [],
    }

    status, stdout, stderr = run_command(
        ["xcrun", "xcresulttool", "get", "test-results", "summary", "--path", str(path), "--compact"],
        timeout=30,
    )
    if status == 0 and stdout.strip():
        try:
            payload["summary"] = json.loads(stdout)
        except json.JSONDecodeError:
            payload["summary"] = stdout.strip()
    else:
        payload["ok"] = False
        payload["errors"].append(stderr.strip() or "could not parse xcresult test summary")

    status, stdout, stderr = run_command(["xcrun", "xccov", "view", "--report", str(path)], timeout=30)
    if status == 0 and stdout.strip():
        payload["coverage"] = stdout.strip()
    elif stderr.strip():
        payload["errors"].append(stderr.strip())

    if args.json:
        emit_json(payload)
    else:
        print(f"xcresult: {path}")
        if payload["summary"] is not None:
            print(json.dumps(payload["summary"], indent=2, sort_keys=True) if isinstance(payload["summary"], dict) else payload["summary"])
        for error in payload["errors"]:
            eprint(f"warning: {error}")
    return 0 if payload["ok"] else 1


def command_assert_xcresult(args: argparse.Namespace) -> int:
    expected_tests = args.expect_test or []
    invalid_expected = [
        name
        for name in expected_tests
        if not isinstance(name, str)
        or not name
        or len(name) > 256
        or has_control_char(name)
        or any(pattern.search(name) for pattern in FORBIDDEN_CONTRACT_TEXT)
    ]
    if invalid_expected:
        errors = ["expected test names must be non-secret printable identifiers"]
        if args.json:
            emit_json({"ok": False, "errors": errors})
        else:
            for error in errors:
                eprint(f"error: {error}")
        return 64

    if args.path:
        summary, errors = load_xcresult_summary_from_bundle(
            Path(args.path).expanduser().resolve(),
            include_tests=bool(expected_tests),
        )
        source_kind = "xcresult"
    else:
        summary, errors = load_xcresult_summary_json(Path(args.summary_json).expanduser().resolve())
        source_kind = "summary-json"

    payload: dict[str, Any] = {
        "ok": False,
        "timestamp": now_iso(),
        "sourceKind": source_kind,
        "errors": errors,
    }
    if summary is not None:
        assertion_summary = summarize_xcresult_assertions(summary, expected_tests, args.require_success)
        payload.update(assertion_summary)
        payload["sourceKind"] = source_kind

    if args.json:
        emit_json(payload)
    else:
        print(f"xcresult proof: ok={payload['ok']} source={source_kind}")
        result = payload.get("result")
        if result:
            print(f"result={result}")
        counts = payload.get("counts")
        if isinstance(counts, dict):
            compact_counts = ", ".join(f"{key}={value}" for key, value in counts.items() if value is not None)
            if compact_counts:
                print(compact_counts)
        assertions = payload.get("assertions")
        if isinstance(assertions, dict):
            for item in assertions.get("expectedTests") or []:
                if isinstance(item, dict):
                    print(f"expected test: {item.get('name')} found={item.get('found')}")
        for error in payload.get("errors") or []:
            eprint(f"error: {error}")
    return 0 if payload["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aak",
        description="Apple Agent Kit dry-run automation commands.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="Inspect an Apple app repo without changing it.")
    inspect_parser.add_argument("--repo", default=".", help="Repository path to inspect.")
    inspect_parser.add_argument("--adapter", help="Optional adapter JSON path to validate and summarize.")
    inspect_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    inspect_parser.set_defaults(func=command_inspect)

    validate_parser = subparsers.add_parser("validate-adapter", help="Validate an Apple Agent Kit adapter JSON file.")
    validate_parser.add_argument("path", help="Adapter JSON path.")
    validate_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    validate_parser.set_defaults(func=lambda args: command_validate_adapter_path(Path(args.path), json_output=args.json))

    manual_job_parser = subparsers.add_parser(
        "validate-manual-remote-job",
        help="Validate a Manual Remote PR Session job request JSON file.",
    )
    manual_job_parser.add_argument("path", help="Manual remote PR session job request JSON path.")
    manual_job_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    manual_job_parser.set_defaults(
        func=lambda args: command_validate_manual_remote_job_path(Path(args.path), json_output=args.json)
    )

    manual_receipt_parser = subparsers.add_parser(
        "validate-manual-remote-receipt",
        help="Validate a Manual Remote PR Session proof receipt JSON file.",
    )
    manual_receipt_parser.add_argument("path", help="Manual remote PR session receipt JSON path.")
    manual_receipt_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    manual_receipt_parser.set_defaults(
        func=lambda args: command_validate_manual_remote_receipt_path(Path(args.path), json_output=args.json)
    )

    fixture_receipt_parser = subparsers.add_parser(
        "validate-fixture-ui-smoke-receipt",
        help="Validate a fixture UI smoke proof receipt JSON file.",
    )
    fixture_receipt_parser.add_argument("path", help="Fixture UI smoke receipt JSON path.")
    fixture_receipt_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    fixture_receipt_parser.add_argument(
        "--verify-artifacts",
        action="store_true",
        help="Verify receipt artifact paths, sizes, and hashes against local files.",
    )
    fixture_receipt_parser.add_argument(
        "--artifact-root",
        help="Root used to resolve relative receipt artifact paths when verifying artifacts. Defaults to the current directory.",
    )
    fixture_receipt_parser.add_argument(
        "--github-output",
        help="Optional GITHUB_OUTPUT file to populate with verified_artifact_paths when verifying artifacts.",
    )
    fixture_receipt_parser.add_argument(
        "--adapter",
        help="Optional adapter JSON path used to require verified artifact paths to match automation.allowedArtifactGlobs.",
    )
    fixture_receipt_parser.add_argument(
        "--platform",
        choices=["macos", "ios"],
        default="macos",
        help="Adapter platform used with --adapter.",
    )
    fixture_receipt_parser.set_defaults(
        func=lambda args: command_validate_fixture_ui_smoke_receipt_path(
            Path(args.path),
            json_output=args.json,
            verify_artifacts=args.verify_artifacts,
            artifact_root=Path(args.artifact_root) if args.artifact_root else None,
            github_output=Path(args.github_output) if args.github_output else None,
            adapter_path=Path(args.adapter) if args.adapter else None,
            platform_name=args.platform,
        )
    )

    physical_receipt_parser = subparsers.add_parser(
        "validate-ios-physical-device-receipt",
        help="Validate an iOS physical-device proof receipt JSON file.",
    )
    physical_receipt_parser.add_argument("path", help="iOS physical-device receipt JSON path.")
    physical_receipt_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    physical_receipt_parser.add_argument(
        "--verify-artifacts",
        action="store_true",
        help="Verify receipt artifact paths, sizes, and hashes against local files.",
    )
    physical_receipt_parser.add_argument(
        "--artifact-root",
        help="Root used to resolve relative receipt artifact paths when verifying artifacts. Defaults to the current directory.",
    )
    physical_receipt_parser.add_argument(
        "--github-output",
        help="Optional GITHUB_OUTPUT file to populate with verified_artifact_paths when verifying artifacts.",
    )
    physical_receipt_parser.add_argument(
        "--adapter",
        help="Optional adapter JSON path used to require verified artifact paths to match physicalDevice.allowedArtifactGlobs.",
    )
    physical_receipt_parser.add_argument(
        "--mode",
        choices=list(IOS_PHYSICAL_DEVICE_MODES),
        help="Expected physical-device mode from the workflow dispatch.",
    )
    physical_receipt_parser.add_argument(
        "--approval-ref",
        help="Expected private approval reference from the workflow dispatch.",
    )
    physical_receipt_parser.set_defaults(
        func=lambda args: command_validate_ios_physical_device_receipt_path(
            Path(args.path),
            json_output=args.json,
            verify_artifacts=args.verify_artifacts,
            artifact_root=Path(args.artifact_root) if args.artifact_root else None,
            github_output=Path(args.github_output) if args.github_output else None,
            adapter_path=Path(args.adapter) if args.adapter else None,
            expected_mode=args.mode,
            expected_approval_ref=args.approval_ref,
        )
    )

    lab_receipt_parser = subparsers.add_parser(
        "validate-ios-device-lab-health-receipt",
        help="Validate an iOS device-lab health proof receipt JSON file.",
    )
    lab_receipt_parser.add_argument("path", help="iOS device-lab health receipt JSON path.")
    lab_receipt_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    lab_receipt_parser.add_argument(
        "--adapter",
        help="Optional adapter JSON path used to require target.deviceAlias to match physicalDevice.deviceAlias.",
    )
    lab_receipt_parser.add_argument(
        "--approval-ref",
        help="Expected private approval reference from the workflow dispatch.",
    )
    lab_receipt_parser.set_defaults(
        func=lambda args: command_validate_ios_device_lab_health_receipt_path(
            Path(args.path),
            json_output=args.json,
            adapter_path=Path(args.adapter) if args.adapter else None,
            expected_approval_ref=args.approval_ref,
        )
    )

    fixture_prepare_parser = subparsers.add_parser(
        "prepare-fixture-ui-smoke",
        help="Prepare a fixture UI smoke command script and artifact outputs from an adapter.",
    )
    fixture_prepare_parser.add_argument("--adapter", required=True, help="Adapter JSON path.")
    fixture_prepare_parser.add_argument("--script", required=True, help="Output shell script path.")
    fixture_prepare_parser.add_argument("--github-output", help="Optional GITHUB_OUTPUT file to populate.")
    fixture_prepare_parser.add_argument("--approval", help="Optional approval token; must be fixture-ui-smoke when present.")
    fixture_prepare_parser.add_argument("--platform", choices=["macos", "ios"], default="macos", help="Fixture platform to prepare.")
    fixture_prepare_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    fixture_prepare_parser.set_defaults(func=command_prepare_fixture_ui_smoke)

    physical_adapter_parser = subparsers.add_parser(
        "validate-ios-physical-device-adapter",
        help="Validate the physical-device-specific adapter contract.",
    )
    physical_adapter_parser.add_argument("--adapter", required=True, help="Adapter JSON path.")
    physical_adapter_parser.add_argument(
        "--mode",
        choices=list(IOS_PHYSICAL_DEVICE_MODES),
        default="readiness",
        help="Physical-device command mode to validate.",
    )
    physical_adapter_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    physical_adapter_parser.set_defaults(func=command_validate_ios_physical_device_adapter)

    physical_prepare_parser = subparsers.add_parser(
        "prepare-ios-physical-device",
        help="Prepare a gated iOS physical-device command script and artifact outputs from an adapter.",
    )
    physical_prepare_parser.add_argument("--adapter", required=True, help="Adapter JSON path.")
    physical_prepare_parser.add_argument("--script", required=True, help="Output shell script path.")
    physical_prepare_parser.add_argument("--github-output", help="Optional GITHUB_OUTPUT file to populate.")
    physical_prepare_parser.add_argument("--approval", required=True, help="Approval token; must be ios-physical-device.")
    physical_prepare_parser.add_argument("--approval-ref", required=True, help="Private approval reference recorded in the receipt.")
    physical_prepare_parser.add_argument("--mode", choices=list(IOS_PHYSICAL_DEVICE_MODES), default="readiness", help="Physical-device command mode to prepare.")
    physical_prepare_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    physical_prepare_parser.set_defaults(func=command_prepare_ios_physical_device)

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

    render_parser = subparsers.add_parser("render-workflows", help="Render workflow templates from an adapter.")
    render_parser.add_argument("--adapter", required=True, help="Adapter JSON path.")
    render_parser.add_argument("--output", required=True, help="Output directory.")
    render_parser.add_argument("--force", action="store_true", help="Allow writing into a non-empty output directory.")
    render_parser.set_defaults(func=command_render_workflows)

    adopter_parser = subparsers.add_parser(
        "prove-ios-physical-adopter",
        help="Prove a private iOS repo can consume the lab-health-gated physical-device workflow.",
    )
    adopter_parser.add_argument("--adapter", required=True, help="Private adapter JSON path.")
    adopter_parser.add_argument("--repo", required=True, help="Adopter repo path.")
    adopter_parser.add_argument(
        "--mode",
        choices=list(IOS_PHYSICAL_DEVICE_MODES),
        default="readiness",
        help="Physical-device mode to validate and optionally run.",
    )
    adopter_parser.add_argument("--output", help="Optional directory for rendered workflow review.")
    adopter_parser.add_argument("--force", action="store_true", help="Allow writing into a non-empty output directory.")
    adopter_parser.add_argument(
        "--run-private",
        action="store_true",
        help="Run the private lab-health and physical-device commands after render proof.",
    )
    adopter_parser.add_argument(
        "--approval-ref",
        help="Sanitized private approval reference required with --run-private.",
    )
    adopter_parser.add_argument(
        "--work-dir",
        help="Optional work directory for prepared scripts and temp proof artifacts.",
    )
    adopter_parser.add_argument(
        "--command-cwd",
        choices=["repo", "work"],
        default="repo",
        help="Directory used to run private commands. Use work for temp-only local proof.",
    )
    adopter_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    adopter_parser.set_defaults(func=command_prove_ios_physical_adopter)

    xcode_parser = subparsers.add_parser("check-xcode", help="Summarize local Xcode readiness without device actions.")
    xcode_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    xcode_parser.add_argument("--adapter", help="Optional adapter JSON path for simulator destination eligibility checks.")
    xcode_parser.add_argument("--platform", choices=["ios", "macos"], default="ios", help="Adapter platform to inspect.")
    xcode_parser.add_argument(
        "--require-simulator-destination",
        action="store_true",
        help="Fail when the adapter's iOS simulator destination is not available.",
    )
    xcode_parser.set_defaults(func=command_check_xcode)

    xcresult_parser = subparsers.add_parser("summarize-xcresult", help="Summarize an existing xcresult bundle.")
    xcresult_parser.add_argument("path", help="Path to an existing .xcresult bundle.")
    xcresult_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    xcresult_parser.set_defaults(func=command_summarize_xcresult)

    assert_xcresult_parser = subparsers.add_parser(
        "assert-xcresult",
        help="Assert that an xcresult summary proves required tests and pass status.",
    )
    assert_xcresult_source = assert_xcresult_parser.add_mutually_exclusive_group(required=True)
    assert_xcresult_source.add_argument("--path", help="Path to an existing .xcresult bundle.")
    assert_xcresult_source.add_argument(
        "--summary-json",
        help="Path to saved xcresulttool summary or tests JSON, useful for sterile fixtures and parser tests.",
    )
    assert_xcresult_parser.add_argument(
        "--expect-test",
        action="append",
        default=[],
        help="Expected XCTest identifier or method substring. May be repeated.",
    )
    assert_xcresult_parser.add_argument(
        "--require-success",
        action="store_true",
        help="Fail unless the summary reports a passing status or zero failed tests.",
    )
    assert_xcresult_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    assert_xcresult_parser.set_defaults(func=command_assert_xcresult)

    hash_artifact_parser = subparsers.add_parser(
        "hash-artifact",
        help="Compute the Apple Agent Kit SHA-256 and size metadata for a file or directory artifact.",
    )
    hash_artifact_parser.add_argument("path", help="Artifact file or directory path.")
    hash_artifact_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    hash_artifact_parser.set_defaults(func=command_hash_artifact)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
