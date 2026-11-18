# Design

## Context

See `proposal.md` for motivation and the two delta specifications for observable contracts. The checkout currently contains documentation and an empty OpenSpec inventory: no package, tests or CI to preserve. Step 1 is an API/ownership library, not a usable terminal provider. The installed Hermes tree and research cache are read-only; no Hermes import is needed here.

The primary local documents were read directly, not inferred from `docs/RESEARCH.md`. Notable corrections/constraints: `features` is an array of `{name, enabled}`; egress rules use `domain` or `ip` (not `host`/`action`); list `name` is a case-insensitive substring; resume is documented idempotent but its exact successful response body/status is not specified. Options fields are described at top level, not under an invented `options` wrapper. No create idempotency key or authoritative name/tag-based ownership mechanism is documented.

## Goals / Non-Goals

**Goals:**
- A small typed Python library with deterministic injection seams and private mutation primitives; all production mutations pass through ownership/lifecycle authorization.
- Controller-crash recovery for recorded exact IDs, bounded uncertainty for lost create receipts, finite resource/time exposure, explicit cleanup failures.
- Reproducible document-derived contract evidence plus real transport tests without cloud authorization.

**Non-Goals:**
- No plugin manifest/registration or BaseEnvironment, exec/files client, shell, guest image/script, CLI, pause API, persistent/attach/checkpoint/VPC modes or changes to Hermes/OS configuration.
- No cloud-account compatibility, production readiness, billing estimate guarantee, complete sandbox/control-plane isolation or automatic orphan adoption claim.
- No guest scratch is generated in Step 1. Later guest work must choose and document a non-/tmp scratch root rather than copy the upstream /tmp examples.

## Decisions

### 1. Small Linux controller library, with explicit dependencies and seams

Implementation layout: `src/hermes_digitalocean_microvm/` with cohesive `config`, `transport`/`api`, `state` and `lifecycle` modules; tests follow those boundaries. Python 3.11+ on Linux is sufficient for dataclasses, monotonic clocks, secure dirfd operations and `fcntl.flock`. Prefer the standard library for runtime HTTP/state/locking, and pytest plus Ruff as development dependencies. No Hermes/doctl runtime dependency or generic provider framework. Do not add abstract repositories or plugin scaffolding.

Inject credential callable, state root/filesystem operations (fault injection around write/fsync/replace), transport, monotonic/wall clocks, sleeper and randomness. A production credential source is supplied by the caller: this library does not search credential files, parse .env, run a CLI or pull arbitrary environment keys. Secret-bearing objects have safe representations. `allow_network` and `allow_paid_operations` are explicit per-controller authorization inputs, not inferred from token presence; default false. In tests they authorize only the injected fake or loopback connection. Creation/resume check both before options or other calls; network-only inspection/cleanup remains possible to stop charges.

Use a context-managed owned session handle retaining its exclusive lock. An explicit close/cleanup operation attempts remote deletion; context exit reports failure without masking the original exception, releases the lock and leaves pending state. No network work in destructors, import or availability checks. Closing a handle without successful deletion does not discard its durable reservation. No public delete-by-arbitrary-ID convenience method; the HTTP API adapter is internal and tested directly as an implementation detail.

Alternative: build provider/exec/files immediately. Rejected because Step 2 owns those contracts and they would obscure lifecycle safety in one implementation pass.

### 2. Configuration, preflight and exact create body

Non-secret configuration is a small validated object, not a new config loader. Required: credential-free OCI reference (bounded to 2048 characters) and lowercase region slug (bounded to 32). Defaults: CPU 1, memory 2048 MiB, idle timeout 300 seconds, no allowed egress, maximum owned resources 1. Accept only documented CPU/MiB pairs; timeout is an integer 30..14400 seconds, serialized as `<seconds>s`, and must fit options. Capacity is 1..16. Reject bool-as-integer, non-finite values, unsupported/unknown keys and image references containing userinfo, whitespace/control characters or URL query fragments. Validate OCI reference syntax rather than treating every `@` as userinfo: `repository@sha256:<digest>` is a valid digest reference, while URL schemes and registry login credentials are not. Image architecture/entrypoint suitability cannot be proved offline and is not asserted.

Allowlist rules are at most 50 normalized, deduplicated destinations; no hidden defaults. ASCII DNS labels (or their explicit punycode form; maximum hostname length 253, at least two labels), optional leading `*.`, or canonical public IPv4 only; reject localhost and its suffix, `.local`, `.internal`, metadata.google.internal, non-global IPv4 and ambiguous numeric-address forms (integer, shorthand or alternate-base encodings) rather than accepting them as hostnames. No DNS lookup is performed. Domains are not proof that DNS cannot resolve privately: this limitation is documented, not solved with an unreliable controller DNS probe. The docs' `203.0.113.5` is a reserved documentation IP: preserve it only in the raw upstream-example fixture; runnable configuration fixtures use a syntactically global address without contacting it. Registry exceptions are platform behavior, not added allowlist entries.

Every new create fetches fresh `GET /v2/microvms/options`. Required fields have strict types; required features appear exactly once with literal boolean true. Validate matching `sizes[]` CPU/memory, `available=true`, requested region in `regions`, positive disk GiB, positive `max_total_count`, `max_memory_bytes`, `max_disk_bytes`, and valid `max_idle_timeout_seconds`. Compare selected memory MiB and disk GiB to byte ceilings using binary units. Enforce profile capacity at `min(configured capacity, max_total_count)`; account use by other profiles/clients remains a server-side quota race. Do not claim to reserve global account capacity or compute a live price. Preserve unknown response fields for forward compatibility only by ignoring them, never by exposing/logging raw objects. Malformed required response fields fail closed.

A canonical create fixture (random values shown as placeholders) is:

```json
{
  "name": "hm-<32-hex-intent>",
  "region": "mkc1",
  "size": {"cpu": 1, "memory": 2048},
  "source": {"oci_ref": "docker.io/library/python:3.13-slim"},
  "networking": "public",
  "ingress": false,
  "auto_resume": true,
  "auto_pause": {"idle_timeout": "300s"},
  "egress_policy": {"default_action": "deny", "rules": [], "credentials": []},
  "insights_enablement": {"metrics": false, "logs": false, "traces": false},
  "tags": ["hermes-domicrovm", "hm-profile-<32-hex-profile>", "hm-intent-<32-hex-intent>"]
}
```

The fixture is document-derived, not captured cloud traffic. Do not send `auto_pause.enabled`, `environment`, VPC UUID, ports, project selection, checkpoint source, or egress credentials. Explicitly disable all three telemetry streams to avoid hidden storage/cost/secret exposure. Ports and http_protocol retain service defaults but cannot become public URLs because ingress is false and URL creation is absent. Management PAT goes only into the controller HTTPS Authorization header. Required scopes are microvm:create/read/update/delete; microvm:access is not needed. Do not pretend options proves token scopes: real 401/403 is handled safely.

### 3. Restricted HTTP and shared finite budgets

Production origin is fixed `https://api.digitalocean.com`; build only allowlisted paths with validated IDs matching `[A-Za-z0-9][A-Za-z0-9_-]{0,127}`. No redirects, proxy environment, alternate base URL, cookies, URL tokens, HTTP debug logging or automatic decompression. Use verified default TLS. Test-only dependency injection connects the same serialization/HTTP machinery to an explicitly bound loopback server without exposing a production HTTP/base-URL setting. Reject compressed responses and invalid framing. Close connections on all paths rather than maintain a pool in this step.

| Budget | Default and hard ceiling |
| --- | --- |
| TCP/TLS connect | 10 seconds, also limited by request/operation deadline |
| Single HTTP request including headers/body | 30 seconds absolute |
| Acquire/resume/delete operation | 180 seconds, including preflight, lock wait, polls, retries and failure cleanup |
| Recovery candidate enumeration | 60 seconds |
| All HTTP attempts in one operation | 100, including every poll/page/retry |
| Per JSON request/response | 1 MiB; cap+1 streaming detection, regardless of Content-Length |
| Response headers | 32 KiB aggregate, at most 100 fields |
| Pagination | per_page=100, at most 10 pages / 1000 items, at most 10 MiB cumulative bodies |
| Session/profile lock wait | 1 second within operation deadline |
| Polling | start at 0.25 seconds, exponential ceiling 2 seconds |
| Retriable single request | at most 3 attempts, backoff 0.25 then 0.5 seconds absent valid Retry-After |
| State | 16 KiB per record, 1024 records per profile, 16 active reservations maximum |

Callers/tests can lower finite budgets but not raise hard ceilings. Use one operation budget object passed downward; nested calls never reset it. A socket idle timeout alone is insufficient: real transport must check the remaining monotonic deadline at each socket receive/send, including status/header parsing and TLS, and cap header bytes before unbounded parser allocation. Use a small deadline-aware bounded socket/reader around standard HTTP parsing or an equivalently proven implementation; do not detach a timed-out request thread that can still create a VM. Contract tests cover slow headers as well as slow bodies and no Content-Length. DNS resolution must also fit the connect deadline. Use a short-lived isolated Python resolver subprocess (no shell; fixed non-secret hostname argument; explicit minimal environment with no inherited credentials), cap output at 16 KiB/eight addresses, and kill/reap it within the same budget on timeout. This is DNS only, never a host-command fallback; it receives neither the credential nor the HTTP request and cannot dispatch HTTP after cancellation. Inject resolver/connection creation in tests and test timeout/reaping locally. Prefer this small bounded helper over an uncancellable getaddrinfo thread or a new async networking framework. Never start an HTTP request after its deadline.

API parsing: 201 plus a validated `microvm` object for create; `microvm` for get; `microvms`, `links`, `meta` for list; top-level documented fields for options; DELETE expects 204 or contextual 404/busy responses. Resume accepts bounded 2xx as an acknowledgement, not as a documented body schema, and always checks GET. Validate exact IDs in envelopes. JSON has a finite nesting limit (32); reject malformed/duplicate JSON keys and invalid essential types. Do not use raw server strings for public exceptions.

GET and documented-idempotent resume/verified DELETE can retry transport errors, 429 and 502/503/504 within both per-request and shared budgets. Transport itself retries only GET. Lifecycle owns mutation retries: after each DELETE outcome it GETs the exact ID before any replay; before resume replay it GETs the exact ID, revalidates ownership and returns if already running. Each individual mutation request retains the three-attempt ceiling, not a fresh retry allowance on each observation. Honor valid non-negative Retry-After delta-seconds or HTTP-date as a minimum delay, using wall time only for HTTP-date conversion and monotonic time for the budget. If too long, stop instead of retrying early. Invalid/past headers use bounded backoff. No jitter is necessary at this small local capacity. No retries for 401/403, malformed/schema errors or general 4xx. DELETE creating/checkpoint-busy 400 is a lifecycle branch, not a generic HTTP retry: observe GET, wait, then retry only the same owned ID within budget. Unexpected 400 fails pending. Never retry create, even on 429, 502 or a locally detected partial write; the API documents no idempotency key. No exec retry behavior is implemented.

Errors expose only locally defined categories, HTTP status, locally defined operation name and bounded validated resource ID/recovery descriptor as needed. Treat credential-equal/containing strings in any nominally safe descriptor or persisted response field as invalid rather than echoing/persisting them; validate credential shape (nonempty bounded single-line token) without including its value in validation errors. Provider `message`, `failure_reason`, code strings, headers, full URL, response body, token/source exception representation and exception chaining are excluded. Test str/repr, logging and `traceback.format_exception`, not just the friendly message. No HTTP response objects or raw config/credential objects escape in errors.

Exec limits (40s, 1 MiB input, 4 MiB combined output) and file limits (64 MiB, 10min, four downloads) are reference evidence for Step 2 only. Step 1 implements neither endpoint, so no transfer can bypass its bounds; future work must establish its own byte-exact and transfer budgets rather than reuse the 1 MiB JSON cap.

### 4. Controller state is exact-ID authority, not a tag janitor

State root is explicitly supplied as an absolute resolved directory within a trusted profile; a future Hermes adapter will supply its actual profile directory. Step 1 does not guess Hermes's profile layout or derive paths from user text. Production root cannot be /tmp or a descendant; tests use repository `.test-state/` (ignored during implementation), with pytest base/scratch paths explicitly beneath it. All project test subprocesses receive a non-/tmp TMPDIR. No guest scratch paths exist.

Under the root: a bounded profile identity/key file, a stable profile lock file, a sessions directory with opaque keyed-hash filenames and stable session lock files. Generate a random 128-bit opaque profile ID and 256-bit local HMAC key, stored 0600. Derive session filename from HMAC-SHA256(key, domain-separated UTF-8 session ID), credential binding from HMAC-SHA256(key, domain-separated token). Persist neither raw session/profile/user text nor the token. A credential-binding change fails closed; automatic token rotation/account migration is deliberately unsupported. A rotated token can still incur outstanding cleanup obligations: retain old state and escalate to the owner rather than claim foreign deletion authority.

Version-1 session record contains only: schema version, opaque profile/session keys, opaque credential binding, phase, 128-bit random intent nonce, generated name and ownership tags, canonical immutable config hash (image/region/size/idle/security policy), exact ID and selected receipt identity if known, timestamps, and local outcome category. Store the selected immutable fields needed for exact identity checks, not raw HTTP requests/responses. Names/tags contain random identifiers only, and the record is at most 16 KiB. Reject invalid/unknown schema/duplicate keys/oversized records. Retain tombstones to prevent accidental same-session recreation; at 1024 distinct session slots fail closed. A slot includes a stable lock file even if no intent record was written, preventing failed acquisitions from creating unlimited lock files. Admit a new lock file under a briefly held profile lock, release that lock before waiting on the session lock, and never unlink stable locks while another process could reference them. Automated pruning, migration and unknown-orphan adoption are Step 3 operational concerns, not hidden eviction.

Linux secure filesystem mechanics: reject symlinks along the supplied path and within the managed tree, and /tmp after resolution; verify trusted state-root and managed descendants are owned by effective UID with 0700/0600. Ordinary system ancestors such as `/` and `/home` are not required to be owned by that UID, but must not allow untrusted replacement of the managed root. Pin directory descriptors, use relative no-follow opens, inspect regular-file/link-count/owner/mode, and create files exclusively. Write a same-directory randomly named 0600 file, flush/fsync, replace through the directory descriptor and fsync the directory. Never use system temporary storage. Unsafe existing state fails; do not silently chmod or migrate it. Trust excludes an attacker controlling the same OS user; separate profiles are logical isolation, not a defense against that attacker.

Use flock on stable lock files, not replaceable JSON inodes. Initialize the profile identity/key exactly once under the profile bootstrap lock, then release it before deriving/acquiring session locks. New session-slot admission likewise holds no session lock, uses the profile lock briefly, then releases it before acquiring the admitted session lock. Acquire session lock first and hold it for the live handle; acquire profile lock only for bounded capacity/count/record updates. Always use that ordering for nested locks. Session lock contention fails after at most one second; no shared live VM handle between workers. Profile lock covers reservation creation/counting; network never happens while it is held. Count every non-deleted reservation including unresolved and cleanup-pending phases. OS process exit releases locks but never state reservations. Different profile roots have independent limits and opaque identities; no global cloud-quota guarantee is made.

Alternative: SQLite or tag-only state. SQLite is unnecessary for at most 16 active resources; tag-only state would authorize foreign deletion and cannot make local crash dispatch atomic. Atomic files plus narrowly held locks have fewer moving parts here.

### 5. Lifecycle and deliberately conservative recovery

Durable phases: `intent`, `uncertain`, `owned`, `delete_pending`, `deleted`, `conflict`. An `intent` found after restart without a durable receipt is treated as `uncertain`; it is impossible to distinguish crash-before-send from crash-after-create safely. Conflicts and every unresolved phase retain capacity. Only a validated successful create receipt grants `owned`, after exact ID/identity persistence. A receipt received but not persisted produces an error carrying the bounded known ID, not an acquired handle; attempt no unrecorded destructive cleanup. The pending intent remains for inspection.

Acquisition flow:
1. Validate configuration and authorization, obtain the session lock and validate profile/credential binding.
2. For an existing owned record: require identical config hash, GET the exact ID and check identity. Never list-select a replacement. Running returns the handle; paused needs explicit paid-authorized resume; transitions are boundedly polled. Deleting/conflicted/uncertain/deleted/missing states never trigger implicit recreation.
3. For a fresh session: fetch/validate options, atomically reserve capacity and fsync the random intent. Only then send one create. Explicit pre-dispatch failures after durable intent conservatively remain unresolved; do not add a fragile replay-safe flag.
4. Validate 201 receipt and identity (ID/name/intent tags/profile tag/region/source/CPU/memory), fsync ownership, then GET/poll the exact ID. Check returned security policy/telemetry for contradictions and fail acquisition closed; ingress itself is create-only and cannot be proven by GET. Returning running is the only success.
5. On owned provisioning failure, attempt exact-ID cleanup only with remaining operation budget; if none remains, persist pending status and return. Do not reset a second 180-second budget on failure.

Running/paused/transitional states are handled explicitly. `creating`, `resuming`, `pausing` wait; paused can resume once the transition settles and authorization permits it; `failed`, `unknown`, `terminating`, `terminated` or unknown future states fail acquisition. Never log failure_reason. Failure cleanup is best effort with visible pending state, not proof of deletion. No keepalive/background process protocol is added.

Reconciliation of an uncertain intent is read-only: list with region, generated name and intent tag as filters; paginate with our own increasing page numbers and validate `links` only for bounded continuation metadata, never follow URLs. Compare full exact name, all random ownership tags and immutable identity locally because name filtering is substring-based. Return at most the bounded descriptors permitted by the enumeration budget and an explicit complete/incomplete flag. Zero/one/multiple exact matches produce `not_found_unresolved`/`candidate_unverified`/`ambiguous`. None promotes ownership or enables automatic delete/resume/create. Repeated reconciliation may find a resource later; an empty eventually consistent list is never proof it was not created. A forged/colliding tag still cannot authorize deletion. Manual owner resolution/adoption tooling is deferred; do not implement an unsafe force/adopt flag now.

Cleanup flow:
1. Require exact durable owned ID, matching profile/session/credential binding and session lock. GET exact ID. Initial GET 404 proves absence of that recorded ID; otherwise compare current ID/name/random marker tags/region/source/size before mutation. Identity mismatch becomes conflict, not a list search.
2. Persist `delete_pending` before sending DELETE. DELETE 204 or contextual 404 is only acknowledgement; connection loss is uncertain. GET the same ID until 404 or budget exhaustion. `terminated` is not enough. GET 401/403 is not absence. If still present, revalidate identity before any subsequent DELETE.
3. Handle creating/checkpoint-busy 400 with bounded observation/retry; an unknown 400 is a pending error. Do not create, pause or capture a checkpoint to make cleanup work.
4. Only exact-ID GET 404 permits fsync `deleted` tombstone and capacity release. Repeated cleanup of a tombstone succeeds without cloud calls. Failed persistence retains the reservation and reports failure, even if the cloud resource may already be gone.

Retrying resume is safe only because the endpoint is documented idempotent. A 2xx/timeout still requires GET running; no assumption that ending an HTTP request cancels anything. Deleting cannot rely on tags, region/name list matching, or DELETE 204 alone.

### 6. Evidence, tests and implementation boundaries

Fixtures live under `tests/fixtures/` with a provenance manifest and small necessary excerpts or exact raw example JSON. Keep an unmodified upstream egress example (including documentation IP and placeholder secret) separate from composed security-default fixtures. Document where each composed field originates. Options/lifecycle response fixtures follow documented field tables but must be labelled synthetic/document-derived, not captured responses; resume success-body shape stays unspecified. Repository tests must not depend at runtime on absolute research-cache paths. No raw secret-bearing source or real account data is copied.

Test layers:
- Unit/injected transport: validators, feature gates, deadline/backoff math, exact serialized payload, safe errors and every lifecycle phase.
- Real loopback HTTP: actual request method/path/query/header/body, strict framing/JSON caps, redirects, Retry-After, lost create/delete responses, delayed/trickled headers/body, malformed envelopes, busy/429 and post-delete GET confirmation. Bind an ephemeral loopback port and a second local redirect target that asserts it receives no Authorization. No guest command execution is simulated as success.
- Real filesystem/process tests: 0700/0600, symlink/unsafe path/state, fsync/replace failures, stable lock semantics, two independently spawned workers racing capacity/session ownership, process exit after persisted intent and delete_pending, credential/profile/session conflicts, record bound and tombstones. Isolate subprocesses beneath repository scratch.
- No real guest script tests, installed-Hermes integration or live calls in Step 1. Report them as not run/deferred, never aggregate them into a generic integration claim.

PR CI builds/tests/lints without DO secrets, gates cloud sockets to loopback within tests, uses repository scratch and has no live workflow job. Build/install package smoke is local packaging evidence only. Dependency installation from package registries by CI tooling is not application/cloud evidence; package code and tests never contact external services. Record each slice's failing test invocation (RED) before implementation, then passing invocation (GREEN); rerunning only green tests is not test-first evidence. Keep implementation evidence in a small development document, and changelog entries only in `docs/CHANGELOG.md` if needed.

### 7. Pinned references and local verification

The following immutable content hashes pin the documents actually read in the read-only cache `/home/o__ni/.hermes/cache/scratch/do-microvm/`. Markdown front matter and text-page labels report 2026-11-16 verification/update. These are local document snapshots, **not live API observations**. Implementation copies only necessary non-secret fixture/excerpt evidence with these pins; do not modify or redownload the cache.

| File | Official URL | SHA-256 |
| --- | --- | --- |
| do-api.md | https://docs.digitalocean.com/products/microvms/reference/endpoints-and-commands/ | 09da60e07da7352e5a410ef9dacb7fc9642fba8f3868df6b8ab857479a140e67 |
| do-egress.md | https://docs.digitalocean.com/products/microvms/how-to/restrict-outbound-traffic/ | d3034439cedd33fad91c93c017652f8abbd210bfa80d869ff01452b8bfdbaffa |
| do-lifecycle.md | https://docs.digitalocean.com/products/microvms/concepts/lifecycle/ | 244e555b01bef959f71a5b591e8d97b5fa82a46caa54d749109468facaeb6fba |
| do-exec.md | https://docs.digitalocean.com/products/microvms/how-to/run-commands/ | 6b8246a3c3fb0e1f3f8696892cbd63a2fdfff732a9233adbc6302df0182fa1b9 |
| do-files.md | https://docs.digitalocean.com/products/microvms/how-to/transfer-files/ | e770a2f5bfc885908dc0759586f89fd08c74b2bb82dc84da111e28ea27f1d6b3 |
| do-pause.txt | https://docs.digitalocean.com/products/microvms/how-to/pause-resume/ | 9031d65a8b07e5af5633719cc4230bd0e1656587f5dd100d8ec2a54ba924c4ee |
| do-limits.txt | https://docs.digitalocean.com/products/microvms/details/limits/ | 3bccef337b534aa7c06e26cf5ac7d0d2139ec988e9e9a5139774c316435ab921 |
| do-net.txt | https://docs.digitalocean.com/products/microvms/concepts/networking-access/ | fae4c9694f00b0457d2130521f5b013f188849a17fe50ddbb254809aa5c751ad |

Field-specific authority: do-api.md sections API Conventions, MicroVM Object, Options Object and API Endpoints; do-egress.md section Restrict Outbound Traffic Using the API provides exact rule shape; do-pause.txt states idempotence/completion semantics; do-lifecycle.md supplies state meanings and indefinite paused billing; do-net.txt/do-limits.txt delimit the isolation claim. The lifecycle prose mentions telemetry updates while the endpoint table only describes PATCH name/tags/idle timeout: avoid the discrepancy entirely by implementing no PATCH in this step. No arbitrary contract is invented to resolve it.

## Risks / Trade-offs

- [No server create idempotency/ownership receipt recovery] → Lost create responses can strand a billable orphan and block the session/capacity. Surface candidates and require owner resolution; never trade foreign deletion risk for convenience.
- [Token rotation/account changes] → Credential binding deliberately refuses inherited authority. Preserve pending state; owner-mediated migration needs a later reviewed procedure.
- [Local files are not a cloud transaction] → Persist-before-send and conservative uncertain states prevent duplicate creation, at the cost of false-positive unresolved intents after crash-before-send.
- [TLS/HTTP deadlines are easy to implement incorrectly] → Real slow-header/body/resolution tests are mandatory; standard idle timeouts alone do not satisfy the contract.
- [DNS/registry/platform controls are external trust] → Explicit deny policy and no private IP configuration reduce exposure, but do not prove metadata resistance, image compatibility or control-plane isolation without later live/security evidence.
- [Tombstones and unknown states consume finite capacity] → Fail closed at documented bounds; no automatic state eviction or tag janitor.
- [No paid validation] → Exact account feature flags, undocumented successful resume payload and actual service compatibility remain unverified; tests cannot establish them.

## Migration Plan

This is a new package; there is no existing state or user migration. After independent specification approval, implement slices with RED/GREEN evidence, then obtain fresh full-diff review and coordinator checks/PR/CI/merge. Installing the package does not register a backend or create resources. Rollback removes the package but **must preserve ownership state and outstanding cleanup obligations**. Do not uninstall/delete state as a substitute for confirming cloud deletion.

No owner-required architecture decision blocks offline implementation. Real account credentials/features, image/region choice and spend authorization remain future explicit live-validation gates. The coordinator updated `docs/PLAN.md` during specification authoring to record owner-created GitHub repository and available push access; this author did not verify remote access. Coordinator PR/head/CI/merge verification remains mandatory regardless, and any renewed GitHub blocker is not permission to start Step 2 or merge locally.
