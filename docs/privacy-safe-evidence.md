# Privacy-Safe Evidence

Automation evidence should prove behavior without exposing private data.

## Allowed By Default

- command names and exit codes
- Xcode version and platform summary
- result bundle paths
- sanitized test summaries
- coverage summaries
- artifact file paths
- hashes or counts of sensitive objects
- screenshots from sterile fixtures when the adapter allows them
- bounded OSLog or structured log excerpts from sterile fixtures

## Not Allowed By Default

- API keys, tokens, signing passwords, or session cookies
- phone numbers, contacts, private URLs, message text, reminder titles, email content
- raw accessibility trees from personal apps
- screenshots of personal apps or accounts
- unredacted device rows when they expose private identifiers

## Receipt Requirement

Before declaring a run complete, the agent should try to disprove the result and record what it checked. Passing happy-path tests alone is not enough.

Fixture UI smoke receipts should include the fixture target, log time window, expected events, observed event count, artifact allowlist, withheld artifacts, privacy assertions, and the strongest attempted disproof. Use sanitized event names or counts in public proof records; keep raw logs local or private when they expose paths, usernames, host details, or product data.

When evidence artifacts are produced locally, validate the receipt with artifact verification before upload:

```bash
python3 scripts/aak.py validate-fixture-ui-smoke-receipt \
  artifacts/fixture-ui-smoke/fixture-ui-smoke.receipt.json \
  --adapter .apple-agent-kit.json \
  --verify-artifacts \
  --json
```

Private fixture scripts can use `python3 scripts/aak.py hash-artifact <path> --json` to populate receipt `sha256` and `sizeBytes` values. File artifacts use normal SHA-256. Directory artifacts, including `.xcresult` bundles, use an AAK manifest hash over sorted contained file paths, file sizes, and file hashes.

Adapter `allowedArtifactGlobs` may use glob patterns, but receipt `evidence.artifacts[].path` values must be literal relative file or directory paths. Do not put `*`, `?`, bracket classes, braces, or negation markers in receipt artifact paths; CI uploads the verified literal paths emitted by the receipt validator. Receipt artifact paths must not be symlinks and must not pass through symlinked directories.

iOS simulator fixture smoke receipts may reference result bundles or simulator logs only through sanitized paths, hashes, sizes, and counts. Keep raw simulator logs, full result bundle internals, UDIDs, and screenshots out of public evidence unless a sterile screenshot policy explicitly allows them.

When an Xcode test run produces a result bundle, assert the bundle before using it as proof:

```bash
python3 scripts/aak.py assert-xcresult \
  --path artifacts/fixture-ui-smoke/fixture.xcresult \
  --expect-test testFixtureViewAppears \
  --require-success \
  --json
```

The assertion output is intentionally small: pass/fail status, sanitized counts, expected-test presence, and errors. Keep raw bundle internals private unless a private adapter explicitly allowlists the bundle artifact.

Expected tests can use exact method names or full XCTest identifiers. The matcher accepts exact path-component matches from `xcresulttool` fields such as `name`, `nodeIdentifier`, and `nodeIdentifierURL`, but it should not accept superstrings.

For local Xcode readiness, prefer:

```bash
python3 scripts/aak.py check-xcode --json
```

The JSON summary reports runtime counts rather than raw simulator rows.
