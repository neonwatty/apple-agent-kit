# Apple Agent Kit Positioning And Landing Page Plan

This document is a public-safe positioning package for Apple Agent Kit. It summarizes what the kit can claim today, where adoption is already proven, what should come next, and how a repo landing page or README homepage should explain the project.

## One-Minute Explanation

Apple Agent Kit is a source-first automation kit for Apple app teams using coding agents and CI.

It gives agents reusable skills, scripts, workflow templates, schemas, and evidence rules for macOS and iOS automation. The public repo owns the generic automation contracts. Private app repos own the adapter values: projects, schemes, bundle identifiers, signing context, runner labels, device choices, fixture commands, and evidence policy.

The point is to make Apple automation delegable and auditable without leaking private app or hardware details.

## Current Capability Map

| Capability | What it enables | Evidence |
| --- | --- | --- |
| Plugin packaging | Codex can discover Apple Agent Kit as a plugin; Claude Code has a source validation path. | `.codex-plugin/plugin.json`; `.claude-plugin/plugin.json`; `docs/install.md`; `scripts/validate-release.py`. |
| Agent playbooks | Agents get task-specific guidance for intake, macOS CI, iOS simulator CI, physical-device gates, fixture UI smoke, runner health, privacy-safe evidence, `xcresult` proof, and closeout review. | `skills/`; `docs/design.md`. |
| Private adapter contract | Public routines stay generic while private repos bind projects, schemes, runner labels, device names, bundle identifiers, signing values, fixture commands, and evidence policy. | `docs/adapter-contract.md`; `templates/adapter.example.json`; `scripts/aak.py validate-adapter`. |
| Dry-run CLI | Maintainers can inspect a repo, validate adapters, render workflows, check Xcode readiness, summarize/assert `xcresult`, prepare fixture smoke scripts, validate receipts, hash artifacts, and validate manual remote PR session contracts. | `README.md`; `docs/design.md`; `scripts/aak.py`. |
| Workflow rendering | A private adapter can render reusable GitHub Actions templates into scratch space before installation. | `templates/github-actions/`; `scripts/aak.py render-workflows`. |
| macOS eligibility | A repo can prove it can consume AAK on a Mac runner without product build/test, app launch, UI smoke, screenshots, WDA, or physical-device work. | `docs/adopting-macos-ci-eligibility.md`; `templates/github-actions/macos-ci-eligibility.yml`; `docs/proof-records/foil-macos-ci-eligibility-2026-06-25.md`. |
| iOS eligibility | A repo can validate an iOS adapter, render workflows, check Xcode readiness, and inspect simulator availability without booting, installing, launching, screenshotting, WDA, UI smoke, or physical devices. | `docs/adopting-ios-ci-eligibility.md`; `templates/github-actions/ios-ci-eligibility.yml`; `docs/proof-records/foil-ios-ci-eligibility-2026-06-25.md`; `docs/proof-records/prcard-ios-ci-eligibility-2026-06-27.md`. |
| macOS fixture UI smoke | A repo can run manual, adapter-gated GUI proof against a sterile fixture app or demo mode, then validate receipt and allowlisted artifacts. | `docs/adopting-macos-fixture-ui-smoke.md`; `skills/macos-fixture-ui-smoke/SKILL.md`; `templates/github-actions/macos-fixture-ui-smoke.yml`; `schemas/fixture-ui-smoke.receipt.schema.json`. |
| iOS simulator fixture UI smoke | A repo can prove deterministic iOS simulator fixture behavior while excluding personal devices, live accounts, production data, WDA/Appium sessions, and physical-device work. | `docs/adopting-ios-simulator-fixture-ui-smoke.md`; `skills/ios-simulator-fixture-ui-smoke/SKILL.md`; `templates/github-actions/ios-simulator-fixture-ui-smoke.yml`. |
| Privacy-safe evidence | Automation can publish receipts with sanitized summaries, counts, hashes, allowlisted artifacts, and explicit non-goals instead of raw private logs or screenshots. | `docs/privacy-safe-evidence.md`; `schemas/fixture-ui-smoke.receipt.schema.json`; receipt examples in `templates/`. |
| `xcresult` proof | Result bundles can be asserted so the intended XCTest or UI smoke method must appear; a passing command alone is not enough. | `skills/xcresult-proof/SKILL.md`; `README.md`; `templates/xcresult-summary.example.json`; `templates/xcresult-tests.example.json`. |
| Runner health | A private adapter can render manual self-hosted Mac runner-health checks and record readiness without product or device automation. | `docs/dedicated-mac-runner-health-checklist.md`; `templates/github-actions/macos-runner-health.yml`; `skills/macos-runner-health/SKILL.md`. |
| Manual remote PR session | GitHub can create a validated exact-SHA job request artifact for a private Mac poller; the public workflow does not run product commands or accept arbitrary shell input. | `docs/manual-remote-pr-session.md`; `templates/github-actions/manual-remote-pr-session.yml`; manual remote session schemas in `schemas/`; `docs/proof-records/prcard-manual-remote-pr-session-2026-06-29.md`. |
| iOS physical-device readiness | A private adapter can manually prepare an approved preview-device readiness or smoke command and validate a sanitized receipt before artifact upload. | `docs/adopting-ios-physical-device.md`; `templates/github-actions/ios-physical-device.yml`; `schemas/ios-physical-device.receipt.schema.json`; `templates/ios-physical-device.receipt.example.json`; `docs/proof-records/prcard-ios-physical-readiness-2026-07-05.md`. |
| PR closeout review | Branch, PR, commit, and dirty-work closeout review can run through Codex-native review helpers. | `skills/codex-pr-closeout-review/SKILL.md`; `skills/codex-autoreview/SKILL.md`; `docs/slim-codex-autoreview.md`. |

## Proof-Backed Adoption

| Repo | Proven lane | Evidence |
| --- | --- | --- |
| `usefoil/foil` | macOS CI eligibility with private adapter materialized from a secret. | `docs/proof-records/foil-macos-ci-eligibility-2026-06-25.md`. |
| `usefoil/foil-ios` | iOS CI eligibility on a hosted macOS runner without product or physical-device automation. | `docs/proof-records/foil-ios-ci-eligibility-2026-06-25.md`. |
| `prcard/prcard-ios` | Repeat iOS CI eligibility proof across another app repository. | `docs/proof-records/prcard-ios-ci-eligibility-2026-06-27.md`. |
| `prcard/prcard-mac` | Manual remote PR session proof with exact-SHA checkout, approved private run profile, sanitized receipt, and private Codex-session resume. | `docs/proof-records/prcard-manual-remote-pr-session-2026-06-29.md`. |
| `prcard/prcard-ios` | Local iOS physical-device readiness proof with approved preview-device resolution, sanitized receipt validation, no install, no launch, no WDA, and no screenshots. | `docs/proof-records/prcard-ios-physical-readiness-2026-07-05.md`. |

Candidate repos should be discussed privately until they have sanitized proof records or explicit approval for public mention.

## Recommended Next Moves

1. Add this positioning to the README homepage or a dedicated landing page.
2. Add a public-safe proof record for the next simulator or fixture UI smoke dogfood run.
3. Prove at least one macOS fixture UI smoke lane on a sterile fixture or demo mode.
4. Prove at least one iOS simulator fixture UI smoke lane with `assert-xcresult`.
5. Repeat manual remote PR session proof until it satisfies the three-consecutive-session dogfood bar in `docs/manual-remote-pr-session.md`.
6. Repeat iOS physical-device readiness through the rendered private GitHub Actions workflow on the approved physical runner.
7. Keep physical-device language conservative: manual, private, explicit-approval automation, not a turnkey device farm.

## Landing-Page Messaging

### Hero

**Apple Agent Kit**

Proof-driven macOS and iOS automation for coding agents.

Reusable Codex and Claude Code playbooks, dry-run scripts, workflow templates, and privacy-safe receipts for Apple app repos. Keep app-specific projects, schemes, signing, runner, device, and fixture details in private adapters.

Primary actions:

- Install and validate the source.
- Inspect an Apple repo.
- Read the adapter contract.

### First-Viewport Promise

In under one minute, a visitor should understand:

- AAK helps agents and CI handle Apple automation work.
- The public repo contains generic contracts, not private app configuration.
- The adoption ladder starts with safe eligibility checks and promotes toward fixture UI smoke, `xcresult` proof, runner health, and manual remote Mac sessions.
- Physical devices and private UI evidence are gated by manual dispatch, private adapters, approval references, and sanitized receipts.

### Page Structure

1. **What it is:** source-first Apple automation kit for agents and CI.
2. **Why it exists:** Apple automation needs proof, receipts, and privacy boundaries before agents can safely run it.
3. **Capability ladder:** intake, adapter validation, workflow rendering, eligibility, fixture smoke, `xcresult`, runner health, manual remote PR session, physical-device readiness.
4. **Public/private model:** public kit versus private adapter responsibilities.
5. **Proof-backed adoption:** eligibility records plus the first manual remote PR session proof.
6. **Start here:** clone, validate release, inspect repo, render workflows.
7. **Safety boundaries:** no hidden product automation, no raw private logs/screenshots, no physical-device work without explicit approval.
8. **Next proof targets:** simulator fixture smoke, macOS fixture smoke, physical-device readiness, and repeated manual remote sessions toward the dogfood bar.

### Messaging Guardrails

Use:

- "proof-driven Apple automation"
- "public contracts, private adapters"
- "eligibility before heavier automation"
- "sterile fixture UI smoke"
- "receipt-backed evidence"
- "explicit physical-device gates"

Avoid:

- "turnkey device farm"
- "automates any Apple app"
- "safe screenshots by default"
- "full QA replacement"
- "physical iPhone testing out of the box"
- "adopted across all repos"

## Suggested README Homepage Shape

```text
# Apple Agent Kit

Proof-driven macOS and iOS automation for coding agents.

Apple Agent Kit gives Codex, Claude Code, and CI reusable playbooks, dry-run
scripts, GitHub Actions templates, schemas, and privacy-safe evidence rules for
Apple app repos. The public kit owns the generic automation contracts; private
adapters supply projects, schemes, runner labels, devices, signing, fixture
commands, and evidence policy.

Start with eligibility. Promote only when the proof is clean.
```

Then show:

- three-command quickstart;
- capability ladder;
- proof-backed adoption;
- public/private boundary;
- links to adapter contract, adoption docs, and proof records.
