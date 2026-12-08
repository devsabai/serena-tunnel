# Serena Tunnel — Cross-Platform Development Plan

Recorded: 2026-12-08
Baseline: `570f5c0` (Windows Portable edition)
Status: Planned / deferred; implementation has not started.

## Objective

Extend Serena Tunnel to Linux desktop while retaining the existing Windows Portable behavior. Use one repository, shared Python application logic and the existing HTML/CSS/JavaScript interface. Produce separate native release artifacts for each operating system. Linux portability means extraction into a writable folder, no application installation or administrator privileges for normal setup, and application-managed runtime and settings under `data/`, subject to supported desktop/system library prerequisites.

## Scope and proposed decisions

- First target: Ubuntu 22.04 and 24.04 desktop x86_64; evaluate Ubuntu 26.04, Linux Mint, Debian and Fedora through compatibility tests before claiming support.
- Retain Windows x64, WebView2, WinForms tray and current portable layout. Avoid regressions in existing workflows.
- Evaluate pywebview with QtWebEngine as the preferred Linux backend; WebKitGTK is an alternative. Validate compatible Python/Qt versions, packaging size, licensing, display protocols and native dependencies before selecting dependencies.
- Initial Linux artifact: PyInstaller one-directory bundle distributed as a `.tar.gz` with executable permissions preserved. AppImage, Linux ARM64 and headless/server operation are later candidates, not initial requirements.
- Keep per-platform runtime binaries and caches separate. Retain compatible settings/project-profile formats where feasible; absolute project paths and runtime caches are not assumed transferable between OSes. Keep API key security improvements in the existing backlog.
- Multi-tunnel management is outside this plan. The five existing backlog items remain deferred (see `BACKLOG.md`).

## Proposed architecture

```text
Shared UI (ui/) + shared application core
  |-- Windows adapter: WebView2, WinForms tray, Job Object, Windows runtime assets
  |-- Linux adapter: Qt/GTK webview, desktop tray, POSIX process groups, Linux assets
  `-- Shared: settings, profiles, runtime orchestration, MCP readiness, logs
```

Suggested adapter responsibilities: platform detection, architecture mapping, GUI startup and dialogs, tray behavior, local runtime environment, executable naming, archive extraction and permissions, process lifecycle and legacy credential migration. Preserve loopback-only MCP and readiness checks. Keep OS-specific imports lazy or isolated.

## Implementation sequence

| ID | Task | Status |
| --- | --- | --- |
| CP-001 | Confirm Linux desktop targets, Qt backend, supported runtime asset names/checksums and dependency requirements | Planned |
| CP-002 | Extract Windows-specific code from `app.py` and `bridge.py` behind platform adapters; preserve `windows_support.py` and `windows_tray.py` behavior | Planned |
| CP-003 | Implement Linux runtime download/setup, archive handling, executable permissions, private environment and managed Python discovery | Planned |
| CP-004 | Implement Linux subprocess lifecycle and cleanup using POSIX process groups; verify cancellation and restart without affecting other processes | Planned |
| CP-005 | Implement Linux GUI startup, folder picker, navigation guard and tray behavior using the selected webview backend; provide a safe visible-window fallback if tray is unavailable | Planned |
| CP-006 | Add reproducible platform-specific dependency definitions and Windows/Linux portable build scripts | Planned |
| CP-007 | Build Linux x64 artifact in a compatible Linux environment and run GUI, first-run setup and live MCP/tunnel smoke tests | Planned |
| CP-008 | Run Windows regression checks, document Linux prerequisites and usage, and publish separate release artifacts after approval | Planned |

## Build and test strategy

- Windows development host: AcerSwiftGo16 (Windows 11). Evaluate WSL2 Ubuntu, a Linux VM, Docker or GitHub Actions for Linux builds; availability is not yet verified. Use a native Linux build environment with a sufficiently old supported glibc baseline. A Windows PyInstaller build is not a Linux executable.
- Test Linux on actual supported desktop environments (X11/Wayland as appropriate); a headless build or WSL smoke test alone does not establish desktop compatibility.
- Verify exact upstream Serena, uv and OpenAI tunnel-client Linux artifacts, architecture and integrity metadata before implementing downloads. Do not assume Windows asset names or ZIP layouts apply to Linux.
- Keep generated artifacts and runtime data outside Git. Use isolated test data and authorized test tunnel credentials; do not disturb the existing active tunnel.

## Acceptance criteria

- Windows portable release continues to build, launch and support connect/stop/restart, diagnostics, profiles and tray behavior.
- Linux x64 portable bundle launches from an extracted writable folder on the supported desktop systems without installing the application or requiring sudo for normal runtime setup; documented system prerequisites are explicit.
- First-run setup prepares compatible local uv, Python, Serena and tunnel-client components; paths and permissions work on Linux.
- Live authorized tunnel connection passes a ChatGPT read/semantic tool check. Stop, restart, cancellation and exit clean up owned processes appropriately. Tray behavior or fallback is tested.
- UI and settings/profile workflows remain consistent; cross-platform path differences are handled and documented. No credentials are committed or logged.
- Build and smoke-test instructions are repeatable; Linux compatibility is claimed only for environments actually verified.

## Current limitations

This is a design and implementation plan, not completed Linux support. Linux build tooling, exact upstream release assets, Qt/GTK dependency choices, desktop integration and target compatibility still require verification. No code changes, Linux builds or tests are included in this plan.
