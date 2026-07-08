# iOS Lab-Health Preflight Private Preview - 2026-07-08

This record summarizes a private preview-device dogfood of the iOS physical-device workflow's same-dispatch lab-health preflight path. The run used a private adapter and private commands outside this repository. Raw device inventory, raw command output, app-specific values, device identifiers, runner details, account content, and local paths are withheld.

## Scope

- Goal: prove that lab-health can be prepared, run, validated, and required to succeed before physical readiness preparation.
- Device target: approved private preview-device alias only.
- Physical mode: `readiness`.
- App install: not attempted.
- App launch: not attempted.
- Screenshots: none.
- Raw accessibility trees: none.
- WDA session: not attempted by the physical readiness receipt.

## Sanitized Result

- Result: succeeded.
- Step count: 9.
- Receipt classes validated:
  - `ios-device-lab-health/v1`
  - `ios-physical-device/v1`
- Lab-health result: succeeded.
- Physical readiness result: succeeded.
- Same approval reference used across lab-health and physical readiness validation: yes.
- Sanitized artifact count: 1.

## Command Classes

| Step | Result |
| --- | --- |
| Validate lab-health adapter | succeeded |
| Validate physical-device readiness adapter | succeeded |
| Prepare lab-health command | succeeded |
| Run private lab-health command | succeeded |
| Validate lab-health receipt | succeeded |
| Assert lab-health receipt result is `succeeded` | succeeded |
| Prepare physical readiness command | succeeded |
| Run private physical readiness command | succeeded |
| Validate physical readiness receipt and artifact hash | succeeded |

## Withheld Evidence Classes

- `raw-device-inventory`
- `raw-preflight-log`
- `raw-wda-process-list`
- `screenshots`

## Strongest Attempted Disproof

The dogfood attempted to disprove readiness by validating the lab-health adapter, running the private lab-health command, validating the lab-health receipt against the current public event policy, requiring the lab-health result to be `succeeded`, preparing the selected physical readiness command only after that gate, running a private readiness status probe, and validating the physical readiness receipt and sanitized artifact hash. No private raw output or identifying device/app values were committed.
