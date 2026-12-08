# Serena Tunnel — Project Backlog

Recorded: 2026-12-08
Source: project status review of commit `570f5c0`.

All items are deferred (`Backlog`). They are not approved for implementation, scheduled, or assigned. Priorities are provisional recommendations and do not imply a commitment to start work.

| ID | Type | Title | Suggested priority | Status |
| --- | --- | --- | --- | --- |
| BL-001 | Security | Secure Runtime API Key storage | High | Backlog |
| BL-002 | Improvement | Complete application icon integration | Medium | Backlog |
| BL-003 | Reliability | Runtime update failure fallback | Medium | Backlog |
| BL-004 | Testing | Add automated regression tests | Medium | Backlog |
| BL-005 | Maintenance | Decide Serena project configuration Git policy | Low | Backlog |

## BL-001 — Secure Runtime API Key storage
- Current state: Runtime API Keys are intentionally stored as plaintext files under `data/runtime-keys/` to support portability. Access to these files exposes the keys.
- Desired outcome: Evaluate secure storage options and an explicit portable migration strategy; document security and portability trade-offs. Do not break existing key reuse or migration without a planned compatibility path.
- Acceptance: Approved storage design, safe migration, no accidental secret logging or Git inclusion, and tests covering storage and portability behavior.

## BL-002 — Complete application icon integration
- Current state: Commit `570f5c0` adds `serena-logo.png`, but the Windows tray uses `SystemIcons.Application` and documented PyInstaller build commands do not set a custom icon.
- Desired outcome: Use the project logo consistently in the application window, notification area and packaged executable.
- Acceptance: Icon is correctly bundled and displayed in source and portable builds; tray behavior is unchanged; build documentation is updated.

## BL-003 — Runtime update failure fallback
- Current state: Release metadata or update failures currently stop connection/diagnostic startup, according to the project documentation.
- Desired outcome: Evaluate fallback to a known-good installed runtime when an update check or download fails, without bypassing integrity or required security checks.
- Acceptance: Valid existing runtimes can be reused on eligible failures with a clear warning; missing, corrupt or incompatible runtimes fail safely; failure scenarios are tested.

## BL-004 — Add automated regression tests
- Current state: No dedicated automated test suite was found in the tracked repository during the review.
- Desired outcome: Cover project profiles, settings, runtime installation/update and process lifecycle using isolated fixtures and mocks where appropriate.
- Acceptance: Repeatable tests run without production credentials or disruption of active tunnels, with documented commands and representative failure-path coverage.

## BL-005 — Decide Serena project configuration Git policy
- Current state: `.serena/.gitignore` and `.serena/project.yml` appeared as untracked files after project activation.
- Desired outcome: Decide which shared project settings should be versioned and which local/generated artifacts should be ignored.
- Acceptance: Document the policy, inspect files for machine-specific or sensitive data before any commit, and update ignore rules or tracked configuration only after approval.

## Workflow

Backlog -> To Do -> In Progress -> Review / Testing -> Done.

Do not start a backlog item until selected for implementation. New feature proposals and release planning are outside the scope of this review backlog.
