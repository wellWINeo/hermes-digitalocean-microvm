# Tasks

Implementation gate: a fresh read-only Pi `zai/glm-5.3` must explicitly APPROVE this exact specification with zero blockers before any code. Implementation belongs to Pi `openai/gpt-6-luna --thinking medium`. Every behavioral slice below records a failing targeted test invocation (RED), then the passing invocation (GREEN), in `docs/IMPLEMENTATION-EVIDENCE.md`; do not mark test-first work complete from green-only runs.

## 1. Package and offline test foundation

- [x] 1.1 Bootstrap the small Python 3.11+ Linux package, pytest/Ruff development setup and ignored repository `.test-state/` scratch; verify local import/package-install smoke and lint, without importing Hermes or registering a backend.
- [x] 1.2 Add test fixtures for injected credential source, clocks/sleeper/randomness, filesystem failure points and loopback connection/resolver seams, with a test network guard denying non-loopback application sockets; RED/GREEN verifies import/config checks read no credentials and make no network calls.
- [x] 1.3 Retain exact upstream egress-example JSON plus composed create/options/lifecycle fixtures and a provenance manifest with the eight source hashes/URLs from design; verify hashes of the read-only sources and tests distinguishing raw examples from synthetic/document-derived fixtures. Do not require research-cache files at test runtime.
- [x] 1.4 Document the offline-only commands and scratch/TMPDIR/pytest base directory in development docs; verify the commands create no project-generated /tmp storage and report mocked, loopback, filesystem/process, Hermes and live evidence separately.

## 2. Validated config and secure preflight slice

- [x] 2.1 RED/GREEN valid defaults and rejected config types/modes/unknown keys, malformed image/region/CPU/MiB/timeout/capacity and credential-bearing inputs; implement only the non-secret configuration contract and document its accepted fields/bounds.
- [x] 2.2 RED/GREEN egress rule serialization for domain/wildcard/public IPv4 and rejection of private/link-local/reserved/metadata/URL/port/CIDR/IPv6/oversized inputs; implement bounded normalization without DNS and document proxy/registry/DNS limitations.
- [x] 2.3 RED/GREEN exact create-body equality against document-derived fixtures, including public networking, ingress=false, deny policy, empty egress credentials, three telemetry=false fields and absence of environment/VPC/checkpoint/ports/raw identifiers; implement the payload builder.
- [x] 2.4 RED/GREEN fresh options parsing, required feature array entries and duplicate/false/missing/malformed gates, available size/region, binary-unit ceilings and idle maximum; implement preflight without clamping or account-quota guarantees and assert every failure sends zero create POSTs.

## 3. Real bounded HTTP and safe error slice

- [x] 3.1 RED/GREEN real loopback method/path/query/header/body contracts for options/list/get/create/resume/delete; implement restricted private API/transport with fixed verified-TLS production origin, no redirects/proxies, validated IDs and test-only connection injection. Verify unsupported endpoint methods do not exist.
- [x] 3.2 RED/GREEN real oversized/trickled status/headers/body, absent/false Content-Length, invalid framing/compression, duplicate/deep JSON, malformed envelopes and mismatched IDs; implement request/header/body/deadline bounds and assert closed sockets with no post-timeout dispatch.
- [x] 3.3 RED/GREEN bounded resolver output/timeout/kill/reap using a local helper fixture and sentinel credential in the parent environment; implement the isolated DNS-only resolver subprocess with minimal explicit environment, no shell and no inherited token. Verify it cannot issue HTTP or outlive its budget.
- [x] 3.4 RED/GREEN GET retry ceilings, shared attempt budget, Retry-After seconds/date/invalid/over-deadline and non-retriable errors using fake clocks plus actual server responses; implement retry scheduling and bounded pagination with local page construction, repeated/malformed/cross-origin links and incomplete results.
- [x] 3.5 RED/GREEN token source failures, malicious provider error/failure_reason/header/descriptor echoes, path injection and redirect to a second local server; sanitize str/repr/logging/formatted tracebacks/state, suppress exception chains and verify the second origin receives no credential. Document safe error categories rather than raw provider text.

## 4. Durable ownership and concurrency slice

- [x] 4.1 RED/GREEN secure profile bootstrap and versioned records beneath injected roots, including concurrent first initialization, 0700/0600, symlink/hardlink/foreign-owner/unsafe-mode paths, unknown schema, size/count caps and malformed JSON; implement atomic directory-relative fsync/replace writes and fail-closed parsing.
- [x] 4.2 RED/GREEN HMAC-derived session/credential bindings, bounded traversal-like/Unicode session IDs, opaque random profile/intent names/tags, and cross-profile/session/credential rejection; implement namespace derivation and verify no raw personal-data-like identifiers or tokens appear in state.
- [x] 4.3 RED/GREEN independently spawned worker races for same-session lock and last available capacity, process-death lock release and persistent unresolved reservations; implement stable flock files, one-second lock bound, session-first nested lock ordering and atomic bounded profile reservations.
- [x] 4.4 RED/GREEN write/flush/fsync/replace/directory-fsync failure boundaries and record/tombstone exhaustion; implement explicit recoverable outcomes with no pre-intent POST, no eviction and no capacity release on persistence uncertainty. Document Linux/trusted-OS-user and token-rotation boundaries.

## 5. Owned acquire and resume vertical slice

- [x] 5.1 RED/GREEN fresh acquisition through a real loopback server: options → durable intent → one create → durable exact-ID receipt → creating/running GET; implement an exclusive context-managed owned handle and verify its identity/security checks before returning running.
- [x] 5.2 RED/GREEN lost/malformed/429/5xx create responses and controller exit at intent-before-send, after send and before durable receipt; implement uncertain state, known-ID error descriptor where available, retained reservations and zero create replay across restarts.
- [x] 5.3 RED/GREEN same-session restart recovery, unchanged-config running reuse, paused resume and GET confirmation, transitional/failed/unknown/missing/conflict/deleted outcomes; implement no automatic replacement, arbitrary attach or persistence mode.
- [x] 5.4 RED/GREEN default-denied network/spend authorization and missing credentials, authorized cleanup with spending disabled, and lifecycle deadlines/attempt bounds; implement explicit gates and bounded failure cleanup using only remaining acquisition budget. Document that Step 1 is not a terminal backend.
- [x] 5.5 RED/GREEN resume retry observation: 2xx without assumed body, lost response already running, still-paused retry, changed identity and Retry-After exhaustion; implement lifecycle-owned mutation retries with fresh exact-ID verification, never generic POST replay.

## 6. Confirmed cleanup and read-only recovery slice

- [x] 6.1 RED/GREEN durable exact-ID authority versus foreign IDs with copied names/tags, receipt identity mismatch and cross-session/profile/credential calls; implement refusal/quarantine before delete/resume and verify no list candidate grants mutation rights.
- [x] 6.2 RED/GREEN cleanup through the actual loopback transport: persist delete_pending → DELETE 204/lost response/404 → same-ID GET until 404, with still-present/terminated/auth-denied outcomes; implement tombstone/capacity release only after confirmed absence.
- [x] 6.3 RED/GREEN creating/checkpoint-busy DELETE 400, unexpected 400, transport/429/5xx retries, identity change between attempts and exhausted shared budgets; implement bounded observation/revalidation before any subsequent DELETE and preserve pending state on every unconfirmed result.
- [x] 6.4 RED/GREEN restart after delete_pending and persistence failure after GET 404, repeated offline tombstone cleanup, handle/context cleanup error reporting and process-lock release; implement retryable recorded-ID cleanup without hiding original errors or using destructors for network calls.
- [x] 6.5 RED/GREEN uncertain-intent discovery with zero/one/multiple candidates, substring near-matches, forged markers, duplicate/incomplete/over-limit pages and eventual later candidates; implement read-only bounded descriptors, no automatic adoption/deletion/create, and document orphan escalation/storage-billing risk.

## 7. Full offline checks and review handoff

- [x] 7.1 Add offline-only GitHub Actions for package smoke, full pytest suite and Ruff with repository scratch, no cloud secrets and no live job; verify the equivalent commands locally and inspect workflow permissions/network guard. Registry dependency installation is not an application API test.
- [x] 7.2 Run full unit, real loopback HTTP and real filesystem/process regression suites plus lint/package smoke and `openspec validate --all --strict --no-interactive`; record commands/results and a requirement-to-test map, explicitly marking guest-script/Hermes/live evidence not run/deferred.
- [x] 7.3 Inspect the complete base-to-working-tree diff for scope, tokens, raw identifiers, /tmp paths, bypass APIs and accidental core/config changes; deliver a concise handoff with RED/GREEN evidence, recovery limitations and any blockers. No commits/pushes/cloud operations by implementation agents.

## Workflow follow-up

- Fresh read-only GLM-5.3 reviews the exact full base-to-head implementation diff, security, tests and specification compliance. Any Luna fixes invalidate prior approval and require fresh review.
- Coordinator independently checks the diff/secrets and runs checks, then opens PR, verifies remote head and CI, squash-merges and reads back merged PR/main. Git/GitHub operations are coordinator-only.
- If GitHub authorization remains blocked, stop at current feature local readiness; no substitute local merge and no Step 2 work. Archive/sync only through the authorized OpenSpec workflow after the project gates.
