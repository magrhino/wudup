# AGENTS.md

## Scope

Repo-local routing/context only for WUDup. Global instructions control default behavior, commits, security, validation, and final response format unless this file gives a more specific repo-local rule.

## Context Budget

- Start with `Path map`; read only rows relevant to the task.
- Prefer `rg`, targeted file reads, manifest reads, and nearby examples.
- If editing a path with a nested `AGENTS.md`, read that file before editing.
- Avoid broad tree reads.

## Path Map

| Path | Purpose | Read first | Edit notes | Avoid unless required |
|---|---|---|---|---|
| `bin/docker-update-from-wud` | Symlink-safe dispatcher for the default Python updater. | `README.md`, `src/wudup/cli.py`, `src/wudup/updater.py`, and dispatcher tests. | Keep argument pass-through exact; preserve `PYTHON_BIN` and `PYTHONPATH` behavior. | Adding updater logic here instead of in Python. |
| `pyproject.toml`, `src/wudup/` | Python updater, WebUI backend, config, DB, planning, Docker/Compose helpers, and CLI entrypoints. | `src/wudup/AGENTS.md`, then the owning module and focused Python tests. | Follow scoped module/test ownership. | Re-adding host CLI wrappers, WUD shell callbacks, or a WebUI file pending source removed at or after the `legacy-file-mode` tag. |
| `webui/` | Vue 3/Vite/TypeScript SPA for the read-only WebUI plus static GitHub Pages demo mode. | `webui/AGENTS.md`, then the owning store/API/component and focused tests. | Follow scoped frontend, store, and demo guidance. | Public demo mutation backends or machine-specific dev assumptions. |
| `Makefile` | Developer convenience targets for WebUI demo state and local dev. | `Makefile`, `webui/package.json`, `webui/scripts/*`, and relevant tests. | Keep targets thin wrappers around checked-in scripts; do not hard-code machine-specific paths. | Production install or release behavior unless the task explicitly targets it. |
| `scripts/lock.sh`, `requirements*.txt`, `.github/actions/setup-python-env/action.yml` | Hashed runtime, build-backend, and CI dependency locks. | `pyproject.toml`, `scripts/lock.sh`, `docs/SONAR_TRIAGE.md`. | Regenerate together with `make lock`; verify wheel-only installs and local source builds without dependency resolution. | Hand-edited hashes or broad binary-only flags. |
| `wud/upstreams.txt`, `scripts/update-lsio-upstreams.py` | LinuxServer.io upstream map read by the Python release-note code from `/app/wud/upstreams.txt`, and its regeneration script. | `src/wudup/release_note_providers.py`, `scripts/update-lsio-upstreams.py`, `tests/test-upstreams-map.sh`. | Keep entries sorted and in the format `tests/test-upstreams-map.sh` validates. | Network calls unless refreshing the map. |
| `wud/release-note-upstreams.txt` | Hand-maintained map from a packaging repo or image to the upstream that publishes its release notes (GitHub repo or link only), read from `/app/wud/release-note-upstreams.txt`. | `src/wudup/release_note_upstreams.py`, `tests/test-release-note-upstreams-map.sh`, `docs/wiki/release-note-notifications.md`. | Keep entries sorted and in the format `tests/test-release-note-upstreams-map.sh` validates; add only upstreams you have confirmed. | LinuxServer.io images, which use `wud/upstreams.txt`. |
| `Dockerfile`, `entrypoint.sh`, `docs/examples/docker-compose.example.yml`, `docs/examples/docker-compose.webui.yml`, `docs/examples/docker-compose.hardened.yml`, `docs/examples/docker-compose.build.yml`, `.dockerignore` | Container packaging for the long-running WebUI container and the in-image updater helpers with Docker CLI access. | `README.md`, `docs/DEPLOYMENT.md`, `entrypoint.sh`, `bin/docker-update-from-wud`, `src/wudup/web.py` for WebUI examples. | Keep the default command non-mutating, keep WebUI examples read-only unless mutation work is explicit, preserve command dispatch and the removed-command guidance, and keep Docker socket or socket-proxy access and host stack mounts explicit. | Re-adding WUD shell callbacks, script sync, the host `updates` wrapper, or TrueNAS status checks (kept at the `legacy-file-mode` tag), or enabling WebUI mutations by default. |
| `tests/` | Local test runner, focused shell tests, Python tests, fake command implementations, WebUI backend tests, and Docker E2E harnesses. | `tests/run-all.sh`, then the focused test for the behavior being changed. | Keep tests temp-dir based; fake Docker for default tests; reserve real Docker mutations for explicit Docker-gated harnesses; keep Python dev dependencies explicit in `pyproject.toml`. | Adding dependencies or broad fixtures when a small shell fake, unittest, or Docker-gated E2E fixture is enough. |
| `scripts/check_maintainability.py`, `maintainability-policy.json` | Committed-blob size ratchet, enforced by the `maintainability` CI job, and its sole threshold/category/exception policy. File size is a review signal; the goal is one clear reason to change per module. | `docs/DEVELOPMENT.md` maintainability section and focused synthetic Git tests. | Resolve a ceiling failure by extracting a genuinely separate responsibility or by raising the ceiling with an updated reason and re-review condition; keep checker changes covered by synthetic Git tests. | Splitting a cohesive owner to get under a number, automatic exceptions, or broad exclusions. |
| `SECURITY.md`, `README.md`, `docs/` | User-facing security policy, overview, deployment reference, examples, and feature explainers. | For security policy changes, `docs/DEPLOYMENT.md`, `.github/ISSUE_TEMPLATE/config.yml`, and security workflow docs; otherwise scripts being described, plus `docs/README.md` for docs routing. | Keep concise, accurate, and free of secrets or machine-specific paths. Keep root README as the short entrypoint, `SECURITY.md` as the private reporting policy, and detailed references under `docs/`. | Operational assumptions not present in code. |
| `docs/examples/template.env`, `docs/examples/webui.env.example` | Example env files: host commands and the WebUI Compose stack. | The env file, `docs/CONFIGURATION.md`, then the code consuming the changed variable. | Keep values example-only, environment-driven, and free of real secrets or machine-specific paths. | Adding new knobs not supported by scripts or README examples. |
| `.gitignore` | Ignore rules for local logs, temp files, WUD output, and desktop metadata. | `.gitignore` only. | Keep generated/runtime data out of Git. | Broad ignore patterns that could hide source files. |

## Key Invariants

- WUD output is a line-oriented file of image/container targets; blank and comment lines are ignored, and optional `sha256=` digest suffixes must stay compatible with the Python updater path.
- Mutating Docker operations require explicit confirmation or `--yes`; `--dry-run` must not pull, restart, clean the WUD file, or otherwise mutate host state.
- Secrets such as Discord webhooks and GitHub tokens must come from the environment or host-local config and must not be logged in full.
- Write error messages and error logs in plain language that a WUDup operator can understand without knowing this repository's internals. State what failed, why when known, and what the operator can do next; put implementation details after that human-readable summary.
- Container defaults assume `/out` for WUD output and `/logs` for state; host paths belong in Compose config, not hard-coded into container scripts.

## Scoped AGENTS

- `src/wudup/AGENTS.md` owns Python backend module boundaries, WebUI backend safety, updater compatibility, and focused Python test guidance.
- `webui/AGENTS.md` owns frontend state, typed API client, components/views, static demo, and frontend validation guidance.
- `webui/src/api/demo/AGENTS.md` owns the static public demo API and fixture contract.
- `.github/AGENTS.md` owns CI workflows, security scanning, dependency bots, Danger, Sonar, GitHub templates, and release automation; read it before editing anything under `.github/` or the root files `renovate.json`, `release-please-config.json`, `.release-please-manifest.json`, `dangerfile.js`, `sonar-project.properties`, or `CHANGELOG.md`.
- Prefer the closest scoped file over expanding root; nested guidance should replace duplicated root detail.
- Each `AGENTS.md` has a sibling one-line `CLAUDE.md` (`@AGENTS.md`) so Claude Code loads it; add the same shim when creating a new scoped `AGENTS.md`.

## Issue Creation

- When creating GitHub issues, start from the matching template under `.github/ISSUE_TEMPLATE/`.
- Categorize issues with the template's existing labels/tags such as `bug`, `enhancement`, and `needs-triage`; only add other existing repo labels when they clearly apply.

## Repo Commands

Use the shell already used by the target script.

| Purpose | Command |
|---|---|
| shell lint | `shellcheck entrypoint.sh bin/docker-update-from-wud` |
| Bash syntax check | `bash -n entrypoint.sh bin/docker-update-from-wud` |
| updater dry run | `bin/docker-update-from-wud --base "$DOCKER_BASE" --file "$WUD_OUT_FILE" --dry-run` |
| full local test suite | `tests/run-all.sh` |
| updater behavior tests | `tests/test-docker-update-from-wud.sh` |
| container entrypoint tests | `tests/test-entrypoint.sh` |
| container build test | `tests/container-build.sh` |
| Docker Compose E2E test | `tests/e2e-docker-compose.sh` |
| deployment compose config check | `docker compose -f docs/examples/docker-compose.example.yml config` |
| long-running WebUI compose config check | `docker compose -f docs/examples/docker-compose.webui.yml config` |
| hardened deployment compose config check | `docker compose -f docs/examples/docker-compose.hardened.yml config` |
| local build compose config check | `docker compose -f docs/examples/docker-compose.build.yml config` |
| container image build | `docker build -t wudup:local .` |
| Python dev dependency install | Check for `.venv/bin/python` first and activate it when present; otherwise run `python3 -m venv .venv`, `. .venv/bin/activate`, then `python -m pip install -e '.[dev]'` |
| Python tests, Ruff, and mypy (any worktree) | `make test` (subset: `make test ARGS="tests/test_python_cli.py -k name"`), `make lint`, and `make typecheck`; use these instead of activating the venv or exporting `PYTHONPATH`. |
| Python backend validation | See `src/wudup/AGENTS.md`. |
| update pip lockfile | `make lock` |
| Live digest verification probe | `tests/live-digest-verification.py alpine:3.20 quay.io/prometheus/busybox:latest` |
| Upstream WUD part-count probe (fails until WUD offers tags with a different number of version parts) | `tests/wud-segment-count-probe.sh 9.6.0` |
| WebUI validation and local dev | See `webui/AGENTS.md`. |
| maintainability checker tests | `python -m pytest tests/test_python_maintainability*.py` and `python -m py_compile scripts/check_maintainability.py` |
| format check | Not configured. |

## Validation Selection

- Shell script change: run syntax checks for the touched shell dialect first, then ShellCheck and the focused test for the touched behavior.
- Updater behavior change: run `tests/test-docker-update-from-wud.sh`; prefer fake Docker tests and `--dry-run` validation with disposable or known-safe WUD input before any mutating run.
- Container packaging change: run `bash -n entrypoint.sh`, ShellCheck through `tests/run-all.sh`, `tests/test-entrypoint.sh`, and `tests/container-build.sh` when Docker is available. Run `tests/e2e-docker-compose.sh` when Docker socket, updater handoff, or real Compose update behavior changes. The container build test validates the Compose examples, builds the image, and smoke-runs the default non-mutating command and removed-command guidance; the Docker E2E test uses a local registry and real Compose stack to verify update wiring.
- Release-note behavior change: follow `src/wudup/AGENTS.md` and the WebUI validation files; avoid live Discord/GitHub calls unless explicitly requested or needed.
- Python updater/config change: use `src/wudup/AGENTS.md`.
- Rich terminal rendering change: create or update focused tests that exercise the Rich-enabled path for the touched surface, using mocks when local Rich is unavailable; run `python3 -m unittest tests.test_python_terminal` plus Python syntax checks before broader suites.
- WebUI frontend change: use `webui/AGENTS.md`; also use `src/wudup/AGENTS.md` when API contracts or auth assumptions change.
- Local WebUI browser check: use the Playwright plugin and the low-token flow in `webui/AGENTS.md`; if the plugin is unavailable, report the fallback used.
- Cross-cutting behavior change: run `tests/run-all.sh` when practical before finishing.
- Docs-only change: no tests required unless examples or commands were changed enough to need syntax validation.
- Unknown command: inspect scripts/docs, then prefer extending `tests/run-all.sh` or a focused `tests/test-*.sh` instead of inventing a separate harness.

## Maintenance Notes

- When adding a top-level file, script, test harness, or user-facing config surface, update the root path map and repo-wide commands/validation only when they add useful routing not already owned by a scoped `AGENTS.md`; workflows and CI/release config belong in `.github/AGENTS.md`.
- Python syntax coverage uses `compileall` in `tests/run-all.sh`; no manifest update is needed when adding, removing, or renaming Python files under the checked directories.
- When creating a new backend module or frontend surface, update the closest scoped `AGENTS.md` if ownership or validation guidance changes.

## Generated/Low-Value Paths

Do not read or edit unless directly required.

- `.DS_Store`
- `*.log`
- `*.tmp`
- `out/`
- WUD runtime output such as `images.todo`

## Nested AGENTS Suggestions

Intentional scoped guides: `src/wudup/AGENTS.md`, `webui/AGENTS.md`, `webui/src/api/demo/AGENTS.md`, and `.github/AGENTS.md`.
Do not add `tests/AGENTS.md` until focused backend test files make test ownership stable enough to replace root guidance.

## Edit Discipline

- Identify the owning path from `Path map` before editing.
- Read nearest implementation and test examples first.
- Make the smallest correct change.
- Prefer scoped guidance over root expansion; update nested `AGENTS.md` files when local rules change.
- Do not normalize formatting outside touched lines.
- Do not move code across directories unless requested.
- If multiple areas are touched, re-check whether nested `AGENTS.md` files apply.
