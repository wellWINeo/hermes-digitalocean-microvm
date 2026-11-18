# Implementation plan

## Goal and decisions
Standalone Python Hermes terminal-provider plugin for the DigitalOcean MicroVM API, not Droplets. No core fork, local-shell fallback or production-server changes. The self-hosting control plane still needs a dedicated restricted service account/container and network controls; moving terminal execution does not isolate all Hermes tools.

- Use official TerminalEnvironmentProvider registration and BaseEnvironment where compatible.
- Small typed/bounded HTTP client; no doctl runtime dependency.
- Deny public ingress and require explicit deny-default HTTP(S) egress allowlist. Keep management PAT on controller only. No VPC/private service connectivity by default.
- Ephemeral session ownership by default. Explicit persistence/attach is deferred, not silently inferred from Hermes defaults. Destruction requires recorded exact owned ID and verified ownership; tags/name alone are insufficient.
- Native exec is limited to 40 seconds and closed stdin. Stage stdin through files. Long commands use a guest job/log/status protocol with bounded polling and process-group cancellation. Ending an HTTP request is not cancelling a remote process.
- MVP excludes PTY/desktop/browser streams and hosted multi-tenant scopes. Unsupported capabilities must refuse rather than run on host.
- All live cloud validation is opt-in; offline tests never establish real API/account compatibility.

## Step 1: API, validated config and owned lifecycle
OpenSpec change `microvm-api-lifecycle`.

Deliver non-secret configuration, controller-only credential handling, bounded HTTP transport, options/feature/size preflight, owned create/get/resume/delete lifecycle, cleanup/recovery semantics and deterministic tests/CI bootstrap. Establish exact request/response contracts from official docs; retain versioned evidence. No terminal integration claim yet.

Acceptance: unit/in-process HTTP contract tests and lint pass; exact security defaults asserted; missing security features fail before create; no blind non-idempotent retry; all polls/pagination/transfers bounded; foreign VMs cannot be deleted; uncertainty and orphan recovery surfaced. Reviewed specification and implementation; verified PR/CI merged to main.

## Step 2: Hermes provider and remote execution vertical slice
OpenSpec change `hermes-remote-execution`.

Deliver plugin manifest/registration, shell and cwd/env snapshot behavior, byte-exact stdin, file transfer, complete guest job/log/status ProcessHandle integration, timeout/interrupt/cancellation, Hermes background operation contract, cheap probe/doctor/setup and secret stripping. Supply OCI guest image/build contract with bash, python3, coreutils and suitable idle entrypoint. Disable unsupported streams/hosted interfaces explicitly.

Acceptance: real installed-Hermes integration tests and real guest protocol scripts in an isolated local test harness, not just mocks; stdin/cwd/nonzero exit/output bounds/cancellation/background semantics verified. Read/write/patch/search tools route through remote environment only. No controller command fallback or secret leakage. Review, PR, CI, merge.

## Step 3: Operational hardening and opt-in live validation
OpenSpec change `operational-readiness`.

Deliver read-only-by-default diagnostic/smoke CLI, ownership-based orphan inspection/recovery, explicit resource/time/cost bounds and cleanup failure reporting, install/configure/uninstall docs, threat model and dedicated control-plane hardening example. Live operations never run without explicit opt-in. No automatic tag-only janitor.

Acceptance: CLI safety paths/cleanup failure tests, package/install/plugin checks and full suite pass; documentation distinguishes offline/Hermes/live evidence. Live smoke requires securely supplied token, account options/features, region/image choice and spend approval. Real create/exec/files/pause/resume/delete required before any production-ready claim. Review, PR, CI, merge.

## Cycle for every step
Sol (gpt-6.1-sol) specification → fresh GLM-5.3 approval → Luna (gpt-6-luna medium) implementation → fresh GLM-5.3 full review → coordinator tests/diff/security verification → PR → green CI → squash merge → verify remote main → next feature. Send concise Russian summary of each approved specification and key decisions.

## External gates
Private repository created by owner and verified: https://github.com/wellWINeo/hermes-digitalocean-microvm . Initial documentation main commit pushed and exact remote SHA verified. Earlier create permission 403 is resolved by owner-created repository; ordinary push access is available.
DigitalOcean token/features and spend permission are not available: paid live smoke is blocked, not simulated as success.

## Evidence
Research: docs/RESEARCH.md. Official Hermes provider docs: https://hermes-agent.nousresearch.com/docs/developer-guide/terminal-environment-plugin . Upstream source inspected at b076b5856cc6b74ab815ea97d866ee5022a5282a; installed source e864515d2651ea0b3420482d5e00ca0eb3586b24. API: https://docs.digitalocean.com/products/microvms/reference/endpoints-and-commands/ and linked exec/files/egress docs (2026-11-16). The implementation must verify actual imported core interfaces, not trust summary names.
