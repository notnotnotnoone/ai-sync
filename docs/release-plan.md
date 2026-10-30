# Initial public release plan

The user authorized repository initialization and release hardening after a review
reproduced configuration loss. Keep the existing Python utility local and simple;
the optional dashboard is outside this release.

## Design

Use an explicit, configurable runtime hub separate from source. Preview by default;
apply only on request. Keep tool adapters separate from atomic storage and backup
handling. Preserve unrelated settings, tool-specific metadata, disabled states and
existing skill directories. Never impose permission or model preferences. Import
MCP definitions additively, rejecting ambiguous conflicts. Allow an explicit
canonical file to resolve those conflicts. Treat unsupported transport conversion
as an error, not a successful partial sync.

Back up exact bytes before changes, check for concurrent edits, and keep a durable
manifest for guarded restoration. File replacements are atomic individually;
multi-file failure triggers best-effort rollback and an error. Do not claim a
filesystem transaction is crash-atomic across files. Tests run only in disposable
homes. No private hub content or harvested third-party skills enter Git.

## Tasks and verification

- [x] Initialize Git and ignore private runtime data before staging any file.
- [x] Add regression tests for unrelated TOML, remote URLs, disabled servers,
  malformed input, conflicts, backup failure, concurrency and exact restoration.
  Run the tests before replacing the unsafe behavior.
- [x] Implement file planning, backups, atomic replacement and guarded restore.
- [x] Correct adapters, remove security-setting synchronization, and make skill
  copying additive without deleting directories or creating junctions.
- [x] Provide init, status, sync, watch and restore CLI operations. Sync defaults
  to preview; watch requires explicit apply; do not install a startup task.
- [x] Add packaging, Windows/Linux CI, README, license, security guidance and
  contributor instructions. Invoke the requested Claude `/init` when available.
- [x] Run tests, lint, wheel build and clean-install smoke checks. Obtain an
  independent code review, fix important findings, and make a local commit.

## Release boundary

Readiness requires the checks above. Live integration with all vendors, public
GitHub publishing, and actual Windows startup installation are separate from the
local release checks. Do not change the user's live agent configuration during
verification. No GitHub remote was supplied; keep initialization local.

## Verification record

- 39 tests passed locally on Windows with Python 3.12, and 39 passed in a fresh
  Python 3.11 environment using the installed wheel.
- Ruff lint and formatting checks passed. Source distribution and wheel built.
- The installed wheel passed preview, apply, second-run idempotence and restore
  in a disposable home away from the checkout.
- Build archive paths and tracked source exclude private runtime content; a
  bounded credential-pattern scan found no matches. This is not a full audit.
- An independent review found stale headers, duplicate JSON keys, disabled-state
  merging and stale transport metadata. Regression fixes were re-reviewed with
  no remaining important findings in that scope.
- CLAUDE.md was authored directly because the installed Claude `/init` command
  could not authenticate. No live agent settings were changed for verification.
- Hosted CI has been configured but has not run; the repository has no remote.
