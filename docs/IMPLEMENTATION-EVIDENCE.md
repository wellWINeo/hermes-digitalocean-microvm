# Step 1 implementation evidence (in progress)

### Task 1.4 — offline development commands and evidence categories (complete)

`docs/DEVELOPMENT.md` documents locked dev dependency sync, `.test-state/` scratch, explicit `TMPDIR`/`TMP`/`TEMP`, pytest `--basetemp`, Ruff, and package build commands. The focused docs regression verifies these directions and the separate evidence labels. That test passed on its first run (green control; no prior failure is claimed). Repository review found `/tmp` only in the documentation prohibition and intentional negative tests/production-root rejection; no test writes there. Pytest artifacts from verification were below repository `.test-state/` (including a nested scratch folder named `tmp`, not host `/tmp`).

- Focused: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task14-red" tests/test_development_docs.py -q` — 1 passed (green control).
- Full pytest with repository scratch: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task14-full" -q` — 191 passed, 3 existing multiprocessing fork deprecation warnings.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed after formatting the new test.
- Package build: `uv build` — source distribution and wheel built successfully.
- `git diff --check` — passed. No Hermes integration or live cloud evidence was run.

Evidence classes: mocked/injected unit tests — run; loopback HTTP — run; real local filesystem/process — run; installed-Hermes integration — not run; live cloud — not run. No credentials, cloud resources, or non-loopback application network were used.

### Task 1.2 — deterministic test seams and offline import/config checks

Added shared pytest fixtures for an explicitly invoked fictional credential source, fake monotonic/wall clocks with bounded sleeper recording, injectable named filesystem failure points, and loopback connection/resolver seams. An autouse socket guard rejects non-loopback connection attempts and non-loopback name resolution; the focused regression verifies the guard rejects a documentation-only non-loopback address, import/config validation do not invoke the credential source, and neither creates sockets nor resolves names. The existing implementation already had offline import/config behavior, so those assertions are green controls; no prior failing behavior is invented as RED evidence.

- Targeted: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task12-green" tests/test_foundation_fixtures.py tests/test_config.py -q` — 10 passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task12-full" -q` — 190 passed, 3 existing multiprocessing fork deprecation warnings.
- Ruff/format/whitespace: `uv run ruff check src tests && uv run ruff format --check src tests && git diff --check` — passed after import-order correction.

Only task 1.2 is addressed; no live credentials, cloud calls, or non-loopback application network were used.

### Task 5.5 — resume observation/retry (complete)

The adapter accepts bounded 2xx resume acknowledgements without assuming a response schema. Lifecycle recovery owns mutation retries: every retry is preceded by a fresh GET of the durable exact ID and full identity comparison; lost responses are reconciled by that GET, and mutation replay occurs only if the exact owned resource remains paused. Retryable HTTP status outcomes and transport ambiguity remain lifecycle-level; create and generic POST replay behavior is unchanged. Retry-After that exceeds the shared operation deadline stops recovery without a second mutation. Still-paused observations are bounded to three resume attempts.

- Existing RED/GREEN evidence: bounded empty-200 acknowledgement in `tests/test_resume_acknowledgement.py`; still-paused and lost-response recovery in `tests/test_lifecycle_recovery.py` (see preceding recorded commands/results).
- New real-loopback coverage: `tests/test_lifecycle_resume_retries.py::test_resume_retry_after_beyond_lifecycle_deadline_stops_mutation` sends 429 with `Retry-After: 181` against the 180-second lifecycle budget and asserts one POST only; `::test_resume_retry_rechecks_identity_before_mutation` changes the returned name on the fresh GET after a retryable 429 and asserts conflict plus no second POST. These were correct before this pass, so they are recorded as green controls, not fabricated RED runs. The first test draft incorrectly expected an unnecessary GET after the retry had already been rejected by the deadline; that harness expectation was corrected before verification.
- Targeted GREEN: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task55-target-green" tests/test_lifecycle_recovery.py tests/test_lifecycle_resume_retries.py tests/test_resume_acknowledgement.py -q` — 7 passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task55-full" -q` — 183 passed, 3 existing multiprocessing fork deprecation warnings.
- `uv run ruff check src tests && uv run ruff format --check src tests && git diff --check` — passed (32 files formatted).

Task 5.5 only is marked complete. No cloud/API resources or external application network were used.


### Task 6.3 — completion verification

Added loopback tests proving unexpected DELETE 400 receives one exact-ID observation, does not retry, and retains `delete_pending`; and a retryable DELETE followed by an identity change is quarantined before any second DELETE. Added a shared-attempt-budget exhaustion control proving no subsequent DELETE and retained `delete_pending`. The latter and the two loopback cases passed on their first run, so they are recorded as green controls, not fabricated RED evidence. The actual RED/GREEN for the lifecycle retry mechanism is recorded in the continuation below; it initially failed six loopback status cases because a subsequent DELETE was not issued.

- Green controls: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task63-red2" tests/test_lifecycle_cleanup_retries.py::test_unexpected_delete_400_retains_pending_without_retry tests/test_lifecycle_cleanup_retries.py::test_identity_change_after_retryable_delete_stops_before_next_delete -q` — 2 passed.
- Budget/targeted: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task63-budget" tests/test_lifecycle_cleanup_retries.py -q` — 9 passed, including retryable 400/429/5xx, identity change, and exhausted shared attempts.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task63-final" -q` — 170 passed, 3 existing multiprocessing fork deprecation warnings. This run preceded formatting-only test edits.
- Final Ruff/format/whitespace: `uv run ruff format tests/test_lifecycle_cleanup_retries.py && uv run ruff check src tests && uv run ruff format --check src tests && git diff --check` — passed after the formatting correction.

No cloud credentials, external application network, or paid resources were used. Task 6.3 only; no overall feature-completion claim.

### Task 6.3 — bounded DELETE retry continuation (incomplete)

Extended `tests/test_lifecycle_cleanup_retries.py` to assert that busy/retriable DELETE outcomes are followed by exact-ID GET and identity validation before a subsequent DELETE. The actual loopback RED run failed all six cases (400, 429, 500, 502, 503, 504): cleanup issued one DELETE and never retried. Implemented at most three lifecycle-owned DELETE attempts. A creating/checkpointing observation after 400 permits another attempt; unexpected 400 remains pending. Transport/runtime and 429/5xx outcomes require an exact-ID GET before replay. Every observed ID is matched to the durable identity; successful DELETE remains unconfirmed until exact-ID GET 404. Failure/exhaustion does not tombstone the record.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task63-red" tests/test_lifecycle_cleanup_retries.py -q` — 6 failed as expected; no retry after DELETE rejection.
- GREEN targeted: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task63-green" tests/test_lifecycle_cleanup_retries.py tests/test_lifecycle_cleanup.py -q` — 13 passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task63-full" -q` — 168 passed, 3 existing multiprocessing fork deprecation warnings.
- Ruff and whitespace: `uv run ruff check src tests && uv run ruff format --check src tests && git diff --check` — passed.

Task 6.3 remains unchecked and incomplete. Still required: explicit unexpected-400 and transport-disconnect behavioral cases; identity change between attempts; shared attempt/deadline exhaustion tests; and assertions that each such unconfirmed outcome retains `delete_pending`. Existing success/negative controls are not claimed as those missing criteria. No cloud/API credentials or external network were used.

### Task 5.4 — authorization gates and acquisition attempt bound (partial)

Added `tests/test_lifecycle_authorization.py` for strict opt-in gates (all default-denied), absent credentials, and lifecycle polling that must terminate even when an injected monotonic clock does not advance. The first RED command failed the authorization and credential cases and hung on the stalled-clock regression until the command timeout, exposing the unbounded fake-API polling loop. Acquisition polling now has an explicit 100-observation ceiling independent of the transport's shared request budget. Existing recovery polling also has a 100-observation ceiling. Updated the earlier 5.1 deadline assertion to reflect the newly required stricter attempt ceiling.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task54-red" tests/test_lifecycle_authorization.py -q` — authorization/credential cases failed and the stalled-clock case timed out after 120s; failure was genuine unbounded polling.
- Historical GREEN at the time: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task54-final" -q` — 144 passed (3 existing fork deprecation warnings).
- Final targeted GREEN controls: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task54-budget-green" tests/test_lifecycle_authorization.py tests/test_lifecycle_cleanup.py -q` — 12 passed, including loopback exact-ID cleanup without paid-operation authorization.
- Final full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task54-final" -q` — 179 passed, 3 existing multiprocessing fork deprecation warnings.
- Final lint/format/whitespace: `uv run ruff check src tests && uv run ruff format --check src tests && git diff --check` — passed (30 files formatted).

Task 5.4 is complete. Explicit cleanup requires network authorization but not paid-operation authorization. Acquisition failure cleanup uses the acquisition's shared `_OperationBudget`; when the deadline/attempt ceiling is exhausted, it leaves durable `delete_pending` rather than resetting the acquisition budget. Explicit cleanup separately uses a fresh bounded budget. `docs/DEVELOPMENT.md` identifies Step 1 as not a terminal backend. No cloud credentials, external application network, or paid resources were used; no overall feature-completion claim is made.

### Task 5.3 — owned-session recovery (partial)

Added a real-loopback RED/GREEN regression for restarting against an existing durable `owned` record: unchanged config plus exact-ID identity verification reuses a running VM without create; paused state invokes resume and then confirms running by GET. The initial RED run failed both cases because acquisition rejected every existing record. Implemented config fingerprint comparison, binding validation, exact-ID GET/identity validation, running reuse, resume confirmation loop, and fail-closed handling for missing/conflicting/terminal/unrecognized observations. No list-based attach, replacement create or persistence mode is added.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task53-red" tests/test_lifecycle_recovery.py -q` — 2 failed, exposing unconditional existing-session rejection.
- GREEN targeted: same environment with `--basetemp="$PWD/.test-state/task53-green"` — 2 passed; both use real loopback HTTP and the production request serialization/transport.
- Lifecycle regression suite: `... uv run pytest --basetemp="$PWD/.test-state/task53-target" tests/test_lifecycle_acquire.py tests/test_lifecycle_poll.py tests/test_lifecycle_recovery.py -q` — 23 passed.

Task 5.3 is complete after the recovery-outcome verification recorded below. Recovery remains limited to durable owned exact IDs; no list-based attach, replacement create or persistence mode is available.

#### Resume observation single-attempt slice

Added a real-loopback regression where resume returns 2xx but the subsequent exact-ID GET still reports paused. This exposed repeated resume mutations until the shared HTTP attempt budget was exhausted. Recovery now issues resume at most once per acquisition attempt; a still-paused observation fails closed with the owned record retained. Running remains reusable, and a successful paused→running observation remains covered by the pre-existing loopback test above.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task53-red-resume" tests/test_lifecycle_recovery.py::test_recovery_does_not_repeat_resume_when_get_still_reports_paused -q` — failed: repeated POST/GET exhausted the API attempt budget instead of failing on the still-paused state.
- GREEN: same environment with `--basetemp="$PWD/.test-state/task53-green-resume" tests/test_lifecycle_recovery.py -q` — 3 passed; request trace asserts exactly GET, one resume POST, GET.
- Full suite: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task53-full" -q` — 129 passed (3 existing multiprocessing deprecation warnings).
- Ruff: `uv run ruff check src tests` — passed. Formatting check was initially red only because the just-edited files needed Ruff formatting; after `uv run ruff format src/hermes_digitalocean_microvm/lifecycle.py tests/test_lifecycle_recovery.py`, rerun both lint and formatting check.

Task 5.3 outcome verification: `tests/test_lifecycle_recovery_outcomes.py` covers transitional-state deadline exhaustion, failed/unknown/deleting/terminated/future states, missing-ID GET 404, identity mismatch quarantine, deleted tombstone refusal, and changed-config refusal before any API call. These deterministic API tests are complementary to real-loopback tests in `tests/test_lifecycle_recovery.py` for same-session running reuse, paused resume plus GET confirmation, and still-paused behavior after exactly one resume. The prior genuine RED/GREEN evidence above records the initial rejection of all existing sessions and its fix; additional outcome cases are green controls, not claimed as new REDs. No replacement, arbitrary attach or persistence mode was introduced.

- Targeted: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task53-final-target" tests/test_lifecycle_recovery.py tests/test_lifecycle_recovery_outcomes.py -q` — 14 passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task53-full" -q` — 140 passed (3 existing multiprocessing fork deprecation warnings).
- Ruff and whitespace: `uv run ruff check src tests && uv run ruff format --check src tests && git diff --check` — passed.

No cloud/API credentials, external application network, or resources were used. Tasks 5.4 and 5.5 remain unchecked; this is not an overall feature-completion claim.

## Task 3.4 — shared operation budget continuation (incomplete)

Inspected `src/hermes_digitalocean_microvm/api.py`: the typed `_OperationBudget` and optional budget forwarding through `options`, `list`, `get`, `create`, `resume`, `delete`, `list_all`, and internal retries were already present. The request loop increments the shared attempt count and caps its per-request timeout to the remaining monotonic duration; socket I/O enforces its own real monotonic deadline. No missing behavior was identified by this pass, so no artificial RED is claimed.

Added `tests/test_api_bounds.py::test_operation_budget_attempt_count_is_shared_across_public_requests`, a green-control test using a fake monotonic clock and intercepted dispatch to verify that two public methods consume the same passed budget (attempts == 2) and dispatch the expected GET paths.

- Green control: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/pytest-base" tests/test_api_bounds.py::test_operation_budget_attempt_count_is_shared_across_public_requests -q` — 1 passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/pytest-base" -q` — 34 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed; 11 files already formatted.

Task 3.4 remains incomplete and unchecked. The prior partial evidence recorded in coordinator scratch logs says unresolved cases include actual-server eligible transport retry ceiling/shared exhaustion, Retry-After seconds/date/invalid/over-deadline with fake clocks and actual responses, non-retriable errors, and complete pagination metadata/link/result cases. These have not been implemented or verified in this pass.

### Shared `list_all` operation budget slice (this pass)

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/pytest-base" tests/test_api_bounds.py::test_list_all_uses_caller_operation_budget_without_resetting_it -q` — failed as expected because `list_all` did not accept a caller-supplied budget.
- GREEN: same command — 1 passed. `list_all` now accepts and reuses the shared `_OperationBudget`, while capping its deadline to the list operation's own 60-second limit; nested page requests consume its attempt counter rather than resetting it.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/pytest-base" -q` — 35 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed; 11 files already formatted.

No cloud/API call, external application network, credentials, or resources were used.

### Retry-After behavioral coverage slice (this pass)

Added `tests/test_retry_after_behavior.py` using the actual loopback HTTP transport and injected monotonic/wall clocks and sleeper. Coverage includes 429/502/503/504, delta-seconds and HTTP-date delays, request/operation deadline rejection with one request and no sleep, expired/invalid/oversized values falling back to bounded backoff, final-attempt/shared-attempt budget boundaries, non-retriable 401/403, malformed JSON/schema, and ambiguous create status remaining single-shot. Fixed two uncovered defects: absurd but finite delta values no longer become enormous sleeps (they use bounded fallback), and parsed non-object JSON schema errors now become the safe transport/response error rather than escaping as `TypeError`. Past HTTP dates now use bounded fallback instead of a zero-delay retry.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/retry-red" tests/test_retry_after_behavior.py -q` — 14 passed, 2 failed, exposing unbounded-magnitude Retry-After handling and uncaught non-object JSON `TypeError`.
- Follow-up test identified that a past-but-valid HTTP-date returned zero delay rather than fallback; implementation corrected this as well.
- GREEN: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/retry-green" tests/test_retry_after_behavior.py -q` — 16 passed.
- Full suite: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/full-check" -q` — 60 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed; 12 files formatted.
- OpenSpec: `openspec validate --all --strict --no-interactive` — passed.

No cloud/API call, external application network, credentials, or resources were used.

### Task 3.4 — pagination completion

Added focused pagination regressions in `tests/test_api_pagination_tail.py` and completed the API behavior in `src/hermes_digitalocean_microvm/api.py`. List requests serialize `region`, `name`, and `tag_name` and construct page values locally (page 1 through 10, `per_page=100`). Loopback server assertions parse query parameters and compare exact values. Same-origin absolute HTTPS and ordinary relative `next` links are validated only as metadata; their page/query/URL is never dispatched. Userinfo, explicit ports, foreign origins, wrong paths, malformed page values, malformed schema/total, duplicate IDs, overfull pages, pagination beyond ten pages and the 1000-item ceiling return `complete=False`. All page retries share the caller deadline/attempt budget and cumulative response bytes; retry response bytes count toward the 10 MiB cap while each response remains constrained by the existing 1 MiB JSON transport limit. Non-retriable/transport failures retain bounded partial results with `complete=False`.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/pagination-red" tests/test_api_pagination_tail.py -q` — 6 failed, 7 passed; exposed missing `tag_name`, rejection of normal absolute same-origin continuation metadata, and absent schema/ID validation. The seven passing link rejection cases are retained as honest green controls, not claimed as regressions.
- GREEN: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/pagination-verified" tests/test_api_pagination_tail.py tests/test_api.py tests/test_retry_after_behavior.py -q` — 41 passed. (The initial pagination test setup was corrected to supply the now-required metadata schema; no production change was reverted.)
- Full suite: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/full-suite" -q` — 76 passed. One preceding full-suite attempt found a test dispatch stub that lacked the new internal `_budget` keyword; the stub was updated to model a valid paginated response and the full suite rerun successfully.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed; 13 files formatted.
- OpenSpec: `openspec validate --all --strict --no-interactive` — passed.

Retry-specific task criteria remain covered by the preceding `tests/test_retry_after_behavior.py` RED/GREEN evidence above (loopback 429/502/503/504 and transport retries, seconds/date/invalid/over-deadline Retry-After, shared attempts, ceilings, create single-shot, and non-retriable outcomes). No external requests or cloud resources were used. Installed-Hermes and live-cloud evidence remain not run/deferred.

### Task 3.5 — credential source and API error safety

Added `from_credential_source` as the explicit caller-triggered credential fetch seam; it exposes a fixed safe error without source exception text or chaining. API credentials are limited to bounded printable ASCII single-line values. Provider non-success responses remain fixed-category errors, credential-containing strings in nominal successful JSON are rejected before results escape, path IDs are validated before dispatch, and redirects are not followed by the restricted transport. The loopback redirect regression confirms the second server receives no request or Authorization header. The API error test traceback formatter was corrected to format each exception independently.

- RED: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest --basetemp "$PWD/.test-state/task35-red" tests/test_api_error_safety.py -q` — 1 failed, 2 passed; genuine failure was missing `_MicroVMAPI.from_credential_source`. The earlier malformed two-argument traceback assertion was corrected before interpreting this RED.
- GREEN: same command after implementation — 3 passed. Additional identity/credential validation control: `... uv run pytest --basetemp "$PWD/.test-state/task35-identity-red" tests/test_api_error_safety.py::test_credentials_are_ascii_and_nominal_identity_echo_is_rejected -q` — 1 passed (the label is the scratch directory name; this was a green control, not a RED run).
- Full suite: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest --basetemp "$PWD/.test-state/task35-full" -q` — 80 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed, 14 files formatted.
- OpenSpec: `openspec validate --all --strict --no-interactive` — passed.

No cloud/API credential was fetched and no external application network request was made. Installed-Hermes and live-cloud evidence remain not run/deferred.

### Joint tasks 4.4 and 5.1 continuation — persistent uncertainty and minimal acquisition

- RED (fresh-process regression): `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task44-reopen-red" tests/test_state_persistence_failures.py::test_reopened_store_keeps_capacity_after_directory_fsync_failure -q` — 1 failed as expected: the reopened store treated a visible `deleted` record as released capacity after directory-fsync uncertainty.
- GREEN: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task44-green" tests/test_state_persistence_failures.py -q` — 8 passed. Persistent per-record uncertainty markers are file-fsynced and directory-fsynced before record replacement; markers remain on failed record writes and count as reservations after reopening. Record replacement's successful directory fsync establishes the new record; removing an old marker is best-effort afterward. An fsync error is not treated as proof either that its data was lost or persisted; before successful record fsync, marker plus prior visible state conservatively retain capacity. Writes use unbuffered `os.write` loops, so there is no separate flush boundary.
- Loopback acquisition: added `lifecycle.acquire` / `OwnedHandle` and `tests/test_lifecycle_acquire.py`. The real local HTTP server asserts GET options → POST create → GET exact ID, checks the durable intent at POST arrival, and sees one create only. `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/lifecycle-check3" tests/test_lifecycle_acquire.py -q` — 1 passed. Two initial attempts exposed incorrect synthetic options nesting and a GET fixture identity mismatch; these were test-fixture diagnosis, not passing claims.
- This is a deliberately minimal acquisition slice, not completion of task 5.1: no explicit zero-POST fsync-failure loopback assertion, transition polling, recovery/reuse/resume, or cleanup implementation yet. Cleanup reports pending (never success). Tasks 4.4/5.1 remain unchecked pending all named criteria.
- No external network, credentials, cloud resources or production API claims.

### Task 4.1 — secure profile bootstrap and versioned records

Implemented `ProfileStore` in `src/hermes_digitalocean_microvm/state.py`. It rejects relative and `/tmp` roots, symlink path components, unsafe managed directory/file modes, foreign ownership, hard-linked state files, malformed/duplicate/oversized JSON and unknown or incorrectly typed schema versions. Profile identity/key bootstrap is serialized by a stable flock file; concurrent first initializers preserve one identity. Version-1 bounded records use validated opaque filename keys, a 16 KiB record cap and 1024-record cap. Writes create exclusive same-directory 0600 files using dirfd-relative operations, loop over writes, fsync the file, atomically replace relative to the pinned directory, then fsync the directory. No state migration or unsafe repair is attempted.

- RED: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest --basetemp="$PWD/.test-state/state-red" tests/test_state.py -q` — collection failed because the required `hermes_digitalocean_microvm.state` module did not exist (expected missing implementation).
- GREEN: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest --basetemp="$PWD/.test-state/state-final2" tests/test_state.py -q` — 9 passed, including concurrent initialization, 0700/0600, symlink/hardlink/foreign-owner/unsafe mode, unknown/bool schema, malformed/duplicate/oversized JSON and record count cap.
- Full pytest: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest --basetemp="$PWD/.test-state/final-suite-2" -q` — 89 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed; 16 files formatted.

The foreign-owner regression deterministically changes the effective-UID check in-process rather than requiring privileged chown. No external API/network or cloud resource was used. Task 4.1 only; later ownership/lifecycle tasks remain unimplemented.

### Task 4.3 — cross-process locks and atomic capacity reservations

Added real independent-process coverage in `tests/test_state_concurrency.py` for two workers contending for a single reservation, same-session lock contention, forced owner-process termination and unresolved reservation persistence. The first targeted run was RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task43-red" tests/test_state_concurrency.py -q` — 3 failed, because session locking/reservation APIs were missing. Implemented permanent stable profile/session flock files, bounded nonblocking one-second lock acquisition, session lock acquisition before the profile lock for reservation updates, and atomic capacity checking plus durable record creation under the profile flock. Unresolved phases continue consuming capacity; lock slots are capped at 1024 and no locks are unlinked during ordinary operation.

- GREEN targeted: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task43-target-final" tests/test_state_concurrency.py -q` — 3 passed. Separate spawned processes prove only one wins the last slot; process termination releases its flock; persisted unresolved records remain reservations.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task43-full-final" -q` — 96 passed.
- Ruff: `uv run ruff check src tests` and `uv run ruff format --check src tests` — passed; 18 files formatted.

No external application network, credentials, cloud resource, or /tmp scratch was used. Task 4.3 only; all other task checkboxes are unchanged.

### Task 4.4 — persistence failure boundaries and exhaustion (partial)

Continuation verification: re-read the state implementation, persistence-failure tests and design. The existing implementation handles short/unbuffered `os.write`, file fsync, replace and directory fsync failures with a safe `StateError`; live-store uncertainty remains counted; no record eviction exists. There is no buffered userspace layer, so a separate `flush()` operation/boundary does not exist. Linux/trusted-OS-user and token-rotation limits are documented in `docs/DEVELOPMENT.md`.

- Targeted GREEN verification: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/target" tests/test_state_persistence_failures.py -q` — 7 passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/full" -q` — 103 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed; 19 files already formatted.
- No new RED/GREEN behavior is claimed in this continuation. Task 4.4 remains incomplete: this repository has no acquisition/lifecycle path or create-dispatch seam, so a real regression proving zero POST before durable intent cannot be written without implementing work from task 5.1. Do not claim task 4.4 complete or mark its checkbox until that behavioral gate can be verified. The earlier RED/GREEN evidence for live capacity retention does not establish restart-safe capacity semantics for directory-fsync uncertainty.

Added `tests/test_state_persistence_failures.py` for injected write, file-fsync, replace and directory-fsync failures, record-limit behavior with 1024 retained tombstones, and capacity preservation when a second reservation is rejected. `_atomic_write` uses unbuffered `os.write`, so there is no userspace flush call/boundary; this is documented rather than inventing a flush operation. Failures are surfaced as `StateError`; uncertain post-replace directory-fsync failure can leave the record visible, and callers must treat this as uncertain, not release capacity. No eviction exists; tombstones count against the record ceiling.

The tests passed on first execution (6 passed), therefore this is green-control evidence only, not RED/GREEN evidence. No RED is claimed. Review exposed remaining task criteria that cannot be represented by the current state-only foundation: a lifecycle acquisition path does not yet exist to prove a durable intent precedes all POSTs or that uncertainty cannot release lifecycle capacity. Task 4.4 must remain unchecked until those criteria have real behavioral tests/implementation. Development docs now state Linux/trusted-OS-user constraints and fail-closed token rotation boundaries.

- Green controls: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task44-red" tests/test_state_persistence_failures.py -q` — 6 passed on first run; not a RED run.
- Test-failure-injection boundaries: write, file fsync, replace and directory fsync; direct `os.write` is unbuffered so flush is not applicable.
- RED (additional missing behavior): `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task44-red" tests/test_state_persistence_failures.py::test_directory_fsync_uncertainty_keeps_deleted_slot_reserved_in_process -q` — 1 failed as expected: a directory-fsync failure left a visible `deleted` record that incorrectly freed profile capacity.
- GREEN: same test with `--basetemp="$PWD/.test-state/task44-green"` — 1 passed after tracking uncertain record keys in the live `ProfileStore`; uncertain records continue consuming capacity until a subsequent successful durable write. Full targeted file using the same green base directory — 7 passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task44-full" -q` — 103 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed (19 files formatted).
- Scope limitation: acquisition/lifecycle POST dispatch does not exist yet, so no-pre-intent-POST behavior cannot be exercised here; durable-intent-before-create remains a task 5.1 gate. Task 4.4 remains unchecked until lifecycle-level criterion is verified. No other task checkboxes changed.

### Task 4.2 — HMAC namespaces and opaque intent markers

Added domain-separated HMAC-SHA256 derivation in `ProfileStore` for bounded UTF-8 session identifiers (1–1024 bytes) and credential bindings. The profile's private random key scopes both derivations to that profile. Added binding-record construction and exact profile/session/credential assertion, plus random 128-bit intent nonce/name/tag generation using the opaque profile ID. State inputs reject empty, oversized and invalid UTF-8 session identifiers. The regression writes a binding record and checks persisted profile/record bytes do not contain traversal-like Unicode/personal-data-like session text or a fictional token; it also checks profile/session/credential cross-binding rejection.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/red/base" tests/test_state_bindings.py -q` — 4 failed as expected because the namespace and intent APIs were absent.
- GREEN: same targeted command with `.test-state/green/base` — 4 passed.
- Full suite: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/full-final" -q` — 93 passed.
- Ruff: `uv run ruff check src tests` and `uv run ruff format --check src tests` — passed (17 files formatted).
- OpenSpec: `openspec validate --all --strict --no-interactive` — passed.

No cloud/API calls, external application network, real credentials, or resources were used. Installed-Hermes and live-cloud evidence remain not run/deferred.

### Task 5.1 — documented state and bounded creation polling

Changed the document-derived lifecycle fixture from invented `status` to documented `state`. Added loopback acquisition coverage for creating → running on repeated GET of the exact receipt ID; every observed record is identity-checked before state handling. Polling uses the same 180-second/100-request `_OperationBudget` as options/create, with injected monotonic clock and sleeper, one-second bounded waits and finite deadline termination. Unexpected identity is rejected; only `creating`/`resuming` continue polling and `running` returns the owned handle.

- RED: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest --basetemp="$PWD/.test-state/task51-red" tests/test_lifecycle_poll.py tests/test_lifecycle_acquire.py::test_loopback_acquire_orders_durable_intent_before_single_create -q` — 3 failed. The real loopback failed because implementation read nonexistent `status`; the new deterministic tests also exposed missing clock/sleeper injection. (The injection failures were test setup/interface failures, not evidence of the polling logic defect.)
- GREEN: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest --basetemp="$PWD/.test-state/task51-final-target" tests/test_lifecycle_poll.py tests/test_lifecycle_acquire.py -q` — 5 passed, including actual loopback transition and identity/deadline cases.

No create replay/recovery was added. No cloud/API credentials or external network were used.

### Task 5.2 — partial uncertainty handling

Added a focused regression for create exceptions (lost response and representative provider failure), malformed receipt with an extractable known ID, durable uncertain phase, retained session reservation, and refusal to call create again after the same store is reopened/re-entered. The failure path maps API errors to a fixed `CreateUncertainError` without chaining provider text. If writing `uncertain` fails, the durable `intent` remains a counted reservation. Malformed receipt exposes only a validated nonempty ID in `resource_id`.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task52-red" tests/test_lifecycle_acquire.py::test_ambiguous_create_is_uncertain_retained_and_not_replayed -q` — 4 failed as expected (exceptions propagated, malformed reply lacked descriptor).
- GREEN: same test with `--basetemp="$PWD/.test-state/task52-green"` — 4 passed.
- Targeted final: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task52-final" tests/test_lifecycle_acquire.py -q` — 6 passed.
- Full suite before final lint-only edits: `... uv run pytest --basetemp="$PWD/.test-state/task52-full" -q` — 115 passed.

The unit RED/GREEN above covers conversion to uncertain state, retained reservation, known-ID descriptor and no replay on re-entry. No cloud access or external application network was used.

#### Real loopback create response controls (this pass)

Extended `tests/test_lifecycle_acquire.py` to exercise real loopback lost response, malformed JSON and malformed envelope with an extractable ID, plus 429 and each 5xx status 500/502/503/504. Each case verifies one POST, durable `uncertain`, and refusal to create again after re-entry. The first execution passed these already-correct paths (8 passed); this is control coverage, not a fabricated RED. Command: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task52-response-green" tests/test_lifecycle_acquire.py::test_loopback_ambiguous_create_response_is_retained_and_never_replayed -q` — 8 passed.

- Acquisition targeted suite: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task52-final-target" tests/test_lifecycle_acquire.py -q` — 10 passed.
- Full suite: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task52-full" -q` — 119 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed (22 files formatted); `git diff --check` — passed.

#### Controller process-exit boundaries

Added a real subprocess regression that terminates the controller after durable intent but before dispatch, after a loopback POST whose response is lost, and after the server returns a receipt but before the owned receipt is durably written. A fresh `ProfileStore` view confirms the slot remains reserved (`intent` or `uncertain`); a second acquisition is refused and never adds another POST. One initial test-harness assertion expected the wrong subprocess exit code for the lost-response case; it was corrected, not represented as a production RED. The existing unit RED/GREEN above remains the actual regression evidence for uncertain/error-descriptor semantics.

- Process boundary verification: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task52-process-final" tests/test_lifecycle_acquire.py::test_controller_exit_retains_intent_and_never_replays_create -q` — 3 passed. Python reports its standard warning that forking a multi-threaded process can be problematic; these isolated test workers exit immediately after the injected boundary and all passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task52-full" -q` — 126 passed.
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed; 22 files already formatted.
- `git diff --check` — passed.

Task 5.2 criteria are verified and only its checkbox is marked complete. No cloud/API credentials or external application network were used. The full feature remains incomplete; later tasks remain unchecked.

### Final handoff audit — tasks 4.4 and 5.1

The current implementation and tests meet the checked criteria for these two tasks. Task 4.4 evidence maps as follows: `tests/test_state_persistence_failures.py` exercises zero/short writes, file and directory fsync, replace failure, record/tombstone limit, and retained capacity for live and reopened stores after directory-fsync uncertainty; `tests/test_lifecycle_acquire.py::test_intent_fsync_failure_sends_no_create` exercises the real loopback server and verifies no create POST when intent persistence fails. The existing RED/GREEN entries above document the regressions and fixes; successful controls are not presented as RED. Writes use direct unbuffered `os.write`, so no separate userspace flush boundary exists. `docs/DEVELOPMENT.md` documents the Linux/trusted-OS-user and token-rotation boundaries. Task 5.1 evidence is the loopback acquisition ordering/single-POST test plus `tests/test_lifecycle_poll.py` creating-to-running, exact-ID polling, identity contradiction and deadline tests. This does not claim any 5.2/5.3 recovery, replay, resume or cleanup behavior.

Final verification: targeted persistence/acquisition/poll tests — 15 passed; complete pytest suite — 111 passed; `uv run ruff check src tests && uv run ruff format --check src tests` — passed (22 files formatted); `openspec validate --all --strict --no-interactive` — passed; `git diff --check` — passed. All pytest scratch and basetemp paths were under repository `.test-state`. No cloud/API credentials or external application network were used.

### Owned cleanup core — implementation continuation (incomplete)

Added `cleanup()` for standalone recovery under the session lock and `OwnedHandle.cleanup()` using the already-held lock, without lock reacquisition. Cleanup requires explicit network authorization only, validates credential/profile/session binding, permits only `owned`/`delete_pending`, validates the recorded bounded ID, GETs that ID, compares exact identity before mutation, persists `delete_pending` before DELETE, and only commits `deleted` after same-ID GET returns typed HTTP 404. Initial GET 404 tombstones without DELETE; tombstone repeat is offline; mismatched ID/name/tags/region/source/strict size conflicts without DELETE. The API adapter now preserves typed HTTP status internally and allows DELETE 404 as acknowledgement; lifecycle no longer infers status by parsing exception strings. Shared `_OperationBudget` is used by acquisition failure cleanup; cleanup is skipped on explicit local acquisition polling limit/deadline and durable pending state is retained. Cleanup errors during acquisition annotate, rather than replace, the original exception.

- RED: first collection of `tests/test_lifecycle_cleanup.py` — failed because `lifecycle.cleanup` did not exist (missing requested implementation interface; no fabricated behavioral failure).
- GREEN: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest --basetemp="$PWD/.test-state/cleanup-green" tests/test_lifecycle_cleanup.py tests/test_lifecycle_recovery.py tests/test_lifecycle_recovery_outcomes.py -q` — 17 passed. The new loopback test verifies GET → DELETE with durable phase observed as `delete_pending` → same-ID GET 404, tombstone, capacity reuse, and offline repeated cleanup. A copied-tag/foreign-ID test verifies conflict with no DELETE; an uncertain phase is denied.
- Full suite: same TMP variables, `uv run pytest --basetemp="$PWD/.test-state/cleanup-full" -q` — 147 passed, 3 existing multiprocessing fork deprecation warnings (81.74s).
- Ruff: `uv run ruff check src tests && uv run ruff format --check src tests` — passed (26 files formatted). `git diff --check` — passed. `openspec validate --all --strict --no-interactive` — 1 change passed.
- No cloud credentials, external application requests, or paid resources were used.

### Task 6.1 — persistence-boundary and handle-repr regressions

Coordinator-reported RED on the unchanged production pins (lifecycle `71e4eaecb3ae246e54314c05ca5c34ea86b5dad2bc459291e4b0a6d399dad4b7`; state `17c80add7733269defab108092e86b25c4de4234173f7e50e608972c6cb819fc`): `tests/test_authority_regressions.py` — 3 failed, 1 passed in 1.85s. Ruff was clean. The genuine failures were credential disclosure in `repr(OwnedHandle)`, cleanup after owned-receipt directory-fsync uncertainty (one DELETE; required zero), and DELETE despite a visible `delete_pending` record with a pending durability marker. Acquired `delete_pending` refusal was the existing passing control. The test names and assertions were preserved.

Minimal fixes: `OwnedHandle` representation now exposes only its resource ID; lifecycle grants acquisition-failure cleanup authority only after the owned receipt write returns successfully; `ProfileStore.has_uncertainty()` allows acquisition/recovery and cleanup to reject visible records while the durable uncertainty marker exists. No authority is inferred from JSON visibility alone.

- GREEN targeted: `TMPDIR="$PWD/.test-state/tmp" TMP="$PWD/.test-state/tmp" TEMP="$PWD/.test-state/tmp" uv run pytest -q tests/test_authority_regressions.py --basetemp="$PWD/.test-state/pytest-task61"` — 4 passed in 1.74s.
- Ruff targeted check/format: `uv run ruff check src/hermes_digitalocean_microvm/lifecycle.py src/hermes_digitalocean_microvm/state.py tests/test_authority_regressions.py && uv run ruff format --check src/hermes_digitalocean_microvm/lifecycle.py src/hermes_digitalocean_microvm/state.py tests/test_authority_regressions.py` — passed, 3 files formatted.
- Full pytest: same repository-local TMP variables, `uv run pytest -q --basetemp="$PWD/.test-state/pytest-full"` — 151 passed, 3 existing multiprocessing fork deprecation warnings, 82.05s.
- `openspec validate --all --strict --no-interactive` — 1 change passed; `git diff --check` — passed.

Task 6.1's remaining authority cases are completed and recorded below. Tasks 5.4 and 6.2 remain incomplete. No cloud credentials, external application requests, or paid resources were used.

Still incomplete and unchecked: task 5.4. Task 6.2 is verified below. Missing task 5.4/6.4 cases include acquisition failure cleanup budget exhaustion through real loopback/fake-clock accounting, initial GET 404 and GET 401/403, handle cleanup original-exception/context behavior, cross-binding cleanup, bool numeric identity rejection, and persistence failure after confirmed absence. No 6.3/6.4 busy/retry/restart claims. Do not imply the full feature is ready.

### Task 6.2 — loopback delete confirmation and capacity release

Extended `tests/test_lifecycle_cleanup.py` with real loopback cases for DELETE 204, a dropped DELETE response, and contextual DELETE 404. Each proves durable `delete_pending` is visible before DELETE, repeated GETs target the exact recorded ID while it remains present in `terminated` state, and only the subsequent GET 404 writes the `deleted` tombstone. The successful path also reserves a new session at capacity after the tombstone. A loopback GET 403 after DELETE verifies cleanup fails closed and retains `delete_pending`; neither terminated nor authorization denial is treated as absence. Cleanup observation uses the existing shared `_OperationBudget` via API calls (100-attempt and deadline caps), and bounded exponential waits.

- Targeted RED attempt before production change: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task62-red" tests/test_lifecycle_cleanup.py::test_loopback_cleanup_observes_terminated_until_same_id_is_absent -q` — 2 passed unexpectedly on the first run. Treat this only as a green control, not RED evidence; the prior implementation's apparent behavior was inconsistent with the inspected single-observation path, so no fabricated failing result is claimed.
- GREEN after bounded observation implementation and added DELETE-404/auth-denied coverage: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task62-final-target" tests/test_lifecycle_cleanup.py -q` — 7 passed.
- Full pytest after all changes: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task62-final-full" -q` — 162 passed, 3 existing multiprocessing deprecation warnings.
- Ruff/format/whitespace after all changes: `uv run ruff check src tests && uv run ruff format --check src tests && git diff --check` — passed.

No cloud credentials, external application requests or paid resources used. Task 6.2 only; task 5.4 and all other unchecked tasks remain incomplete.

### Task 6.3 — cleanup retry continuation (incomplete)

Added `tests/test_lifecycle_cleanup_retries.py` with real loopback responses for DELETE 400, 429, 500, 502, 503 and 504. The regression verifies that each failed/ambiguous DELETE is followed by exact-ID GET observations, generic transport does not replay DELETE, and only a subsequent GET 404 can write `deleted`. On the current implementation this is a green control for the no-blind-replay/confirmation safety invariant; it does **not** demonstrate the required busy/retriable subsequent DELETE behavior. The test file's initial run was RED on assertions after the final GET because the event assertion omitted the 404 confirmation GET; this was a test expectation error, corrected before the 6-pass control. No production behavior RED is claimed.

- Targeted controls: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task63-controls" tests/test_lifecycle_cleanup_retries.py -q` — 6 passed.
- Full suite initial attempt: same TMP variables, `uv run pytest --basetemp="$PWD/.test-state/task63-suite" -q` — 162 passed, 6 failed due to the just-added incorrectly expected event trace; corrected and rerun: `uv run pytest --basetemp="$PWD/.test-state/task63-final" -q` — 168 passed, 3 existing multiprocessing deprecation warnings.
- Ruff on initial test: failed on import ordering/format; fixed with `uv run ruff check --fix tests/test_lifecycle_cleanup_retries.py` and `uv run ruff format tests/test_lifecycle_cleanup_retries.py`. Final `uv run ruff check src tests && uv run ruff format --check src tests && git diff --check` — passed.

Task 6.3 remains unchecked and incomplete. Still missing: discriminate creating/checkpoint-busy 400 from unexpected 400 without exposing provider text; bounded operation-owned retries after observation, with same-ID identity revalidation between attempts; tests for identity change, fake-clock shared attempt/deadline exhaustion and pending-state retention on all unconfirmed outcomes; full pytest/Ruff rerun. No external requests/resources or credentials were used.

### Task 6.1 — durable exact-ID mutation authority

Added `tests/test_authority_exact_id.py`. Final focused coverage verifies cleanup and resume reject/quarantine a foreign ID even when it copies the durable resource's name and both random tags; a receipt with contradictory identity stays `uncertain` and is never deleted; cross-session cleanup, cross-credential resume, and cross-profile cleanup make no API calls; and an uncertain list candidate cannot authorize cleanup or resume. List candidate behavior is checked as a negative control: neither lifecycle operation invokes list, and no mutation-capable call is dispatched.

- Initial test run: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task61-red" tests/test_authority_exact_id.py -q` — 2 failed, 5 passed. Investigation found the different-session acquisition behavior is valid as a distinct acquisition identity, so that assertion was narrowed to cleanup of the original resource; the other failure was an invalid test import and was corrected. No product regression is claimed from these failures.
- Behavioral fixture correction: a follow-up failed because a different receipt ID with otherwise valid identity represented an altered-GET scenario, not a contradictory receipt. The final test uses the receipt ID with a mismatched name, accurately exercising receipt identity rejection.
- GREEN focused: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task61-green" tests/test_authority_exact_id.py tests/test_authority_regressions.py tests/test_lifecycle_cleanup.py tests/test_lifecycle_recovery_outcomes.py -q` — 25 passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task61-full" -q` — 158 passed, 3 existing multiprocessing fork deprecation warnings.
- Ruff/format: `uv run ruff check src tests && uv run ruff format --check src tests` — passed (28 files formatted). `git diff --check` — passed.

Task 6.1 is marked complete only. No cloud credentials/resources or external application network were used. Other tasks remain incomplete; this is not an overall feature-completion claim.

### Task 6.4 — restart-safe confirmed cleanup and context lifecycle

Changed handle/context exit to attempt exact owned cleanup with a fresh bounded 180-second operation budget (not the acquisition budget); standalone cleanup already creates this separate budget. Graceful exit now propagates cleanup failure when no body exception exists, and on a body exception preserves it while attaching only a fixed safe pending-cleanup note. `cleanup()` closes the held session lock once on success or failure; no destructor performs network work. Test fixtures that intentionally retain a VM now explicitly abandon the handle/lock as abrupt-worker-exit simulations instead of relying on graceful context exit. The test name `test_context_exit_preserves_body_error_and_releases_lock_without_network` remains for baseline compatibility; its docstring records that cleanup is now attempted.

Recovery tests reopen `ProfileStore` for persisted `delete_pending`, tombstone-write failure/retry and absence-marker-write failure/retry. They assert cleanup uses only the recorded ID and that marker persistence failure cannot produce a tombstone. Repeated cleanup of confirmed deleted records remains offline. A separately spawned process proves a failed handle cleanup released the session flock. A clock-expired acquisition budget test proves explicit cleanup receives a fresh budget bounded to 180 seconds. A RED context-exit run failed because the body exception had no cleanup note (cleanup was never attempted); after implementation the original exception remains and receives only the safe pending note. Restart and persistence recovery tests passed as green controls on first run; no false RED is claimed for them.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task64-context-red" tests/test_lifecycle_cleanup_recovery.py::test_context_exit_preserves_body_error_and_releases_lock_without_network -q` — 1 failed as expected: graceful exit did not attempt cleanup or add the required safe note.
- GREEN focused: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task64-final-focused" tests/test_lifecycle_cleanup_recovery.py tests/test_lifecycle_cleanup.py tests/test_lifecycle_cleanup_retries.py -q` — 24 passed.
- Compatibility regression target: `... uv run pytest --basetemp="$PWD/.test-state/task64-regressions" tests/test_authority_regressions.py tests/test_lifecycle_acquire.py tests/test_lifecycle_poll.py tests/test_lifecycle_recovery.py -q` — 28 passed, 3 existing fork deprecation warnings. The first full-suite run timed out after 180 seconds because prior tests treated graceful context exit as a simulated crash and waited for an unresolved resource to disappear; fixtures were corrected to model abrupt worker exit explicitly, as required by the design.
- Full pytest after fixture correction: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task64-full2" -q` — 179 passed, 3 existing multiprocessing fork deprecation warnings, 94.09s.
- Ruff/format/strict spec/whitespace: `uv run ruff check src tests && uv run ruff format --check src tests && openspec validate --all --strict --no-interactive && git diff --check` — all passed; Ruff reported 30 files formatted and OpenSpec reported 1 change passed.

No cloud credentials, external application network, or paid resources were used. This completes task 6.4 only; it is not an overall feature-completion claim.

### Task 6.5 — read-only uncertain-intent discovery

Added typed `ReconciliationResult`/`RecoveryCandidate` and `reconcile_uncertain`. It requires explicit network authorization and a valid profile/session/credential binding, accepts only durable `intent`/`uncertain` records, takes the session lock, and enumerates through bounded `list_all` using region, generated name and intent-tag filters. It exact-compares full generated name, both opaque tags, region, OCI source and size locally; provider name matching is only substring filtering. Only bounded ID/name/region/state descriptors escape. Outcomes are `not_found_unresolved`, `candidate_unverified`, `ambiguous`, or `incomplete`; incomplete enumeration returns no candidates. No state transition/adoption, create, resume or delete is performed. Repeated calls can discover later-visible candidates. `docs/DEVELOPMENT.md` documents owner escalation and possible continuing storage/other applicable billing for an orphan.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task65-red" tests/test_uncertain_discovery.py -q` — collection failed because `reconcile_uncertain` did not exist (the intended missing-implementation failure).
- GREEN focused: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task65-green" tests/test_uncertain_discovery.py tests/test_api_pagination_tail.py -q` — 20 passed. Discovery tests cover zero/one/multiple exact candidates, substring near-matches, copied/forged markers not matching full identity, incomplete results, repeated discovery revealing a later candidate, no mutation/state promotion, and retained reservation. Existing real-loopback pagination tests exercise page construction/link handling; pagination regressions cover duplicate IDs, malformed/incomplete pages, overfull pages and the ten-page ceiling. The initial GREEN attempt had two test-harness assertion defects (budget included in recorded kwargs; session key was incorrectly expected in random intent data); corrections were test-only and the final targeted run passed.
- Full pytest: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task65-full" -q` — 187 passed, 3 existing multiprocessing fork deprecation warnings.
- Ruff/format: `uv run ruff check src tests && uv run ruff format --check src tests` — passed (33 files formatted). OpenSpec validation and `git diff --check` are run for final verification.

No cloud resources, credentials or non-loopback application network were used. Task 6.5 only; no claim of overall feature completion.

### Task 7.1 — offline GitHub Actions

Added `.github/workflows/offline.yml` with a single package/tests/lint job: package build and no-dependency wheel smoke-install/import, full pytest, Ruff lint and format check. The workflow grants only `contents: read` at workflow and job scope, declares no secrets or cloud authorization, and has no live-resource job. All `TMPDIR`/`TMP`/`TEMP` and pytest basetemp paths use repository `.test-state/`. The autouse pytest socket guard rejects non-loopback connect/create_connection/DNS resolution, so application tests are constrained to loopback; registry access is limited to installing pinned tooling/dependencies and is not reported as API testing. The workflow regression verifies its requirements and that the network guard is enabled for pytest.

- RED: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task71-red/base" tests/test_ci_workflow.py -q` — 1 failed, 1 passed; the missing workflow was detected.
- GREEN: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task71-green-final" tests/test_ci_workflow.py -q` — 2 passed.
- Local workflow-equivalent package smoke: `uv sync --locked --dev`; `uv build`; `uv pip install --no-deps --target .test-state/package-install dist/*.whl`; `PYTHONPATH="$PWD/.test-state/package-install" uv run python -c 'import hermes_digitalocean_microvm'` — passed. `python -m pip` was unavailable in the local uv environment, so the workflow uses `uv pip`, which succeeded locally and does not fetch project dependencies.
- Full suite: `TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task71-full-final"` — 193 passed, 3 existing multiprocessing fork deprecation warnings.
- Ruff: `uv run ruff check src tests` and `uv run ruff format --check src tests` — passed. `git diff --check` — passed.

Task 7.1 is complete only. No credentials, cloud resources, or external application network requests were used; no overall feature-completion claim is made.

### Task 7.2 — full offline verification and requirement-to-test map

All scratch and pytest basetemp paths for this verification were under repository `.test-state/`. The autouse socket guard in `tests/conftest.py` remained active throughout; application network traffic was loopback-only. No code behavior was changed in this verification task, so no new RED/GREEN run is claimed; the existing behavioral RED/GREEN records above remain the implementation evidence.

- Full unit + real loopback HTTP + real filesystem/process regression suite: `mkdir -p .test-state/task72-full && TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" uv run pytest --basetemp="$PWD/.test-state/task72-full/pytest-base" -q` — **193 passed**, 3 existing multiprocessing fork deprecation warnings, in 100.72s.
- Ruff: `uv run ruff check src tests` — passed; `uv run ruff format --check src tests` — passed (37 files already formatted).
- Package build/smoke: `uv build` — source distribution and wheel built; `uv pip install --no-deps --target .test-state/task72-package-install dist/*.whl` and `PYTHONPATH="$PWD/.test-state/task72-package-install" uv run python -c 'import hermes_digitalocean_microvm'` — passed. This verifies wheel installation/import only, not Hermes registration or runtime integration.
- Specification: `openspec validate --all --strict --no-interactive` — passed (1 change); `git diff --check` — passed.

Requirement-to-test map (covered by the full pytest invocation above):

| Requirement/evidence class | Regression tests |
| --- | --- |
| Config, offline import, payload contract, egress and preflight | `tests/test_config.py`, `tests/test_foundation_fixtures.py`, `tests/test_payload.py`, `tests/test_preflight.py` |
| Actual HTTP transport contracts, bounds, retries, pagination and error safety over loopback | `tests/test_api.py`, `tests/test_api_bounds.py`, `tests/test_api_error_safety.py`, `tests/test_api_pagination_tail.py`, `tests/test_retry_after_behavior.py` |
| Acquisition, uncertainty, recovery, resume, cleanup and reconciliation over real loopback HTTP | `tests/test_lifecycle_acquire.py`, `tests/test_lifecycle_poll.py`, `tests/test_lifecycle_recovery.py`, `tests/test_lifecycle_recovery_outcomes.py`, `tests/test_lifecycle_resume_retries.py`, `tests/test_resume_acknowledgement.py`, `tests/test_lifecycle_cleanup.py`, `tests/test_lifecycle_cleanup_retries.py`, `tests/test_lifecycle_cleanup_recovery.py`, `tests/test_uncertain_discovery.py`, `tests/test_authority_exact_id.py`, `tests/test_authority_regressions.py` |
| Real filesystem durability, permissions, failure boundaries and independently spawned process/lock behavior | `tests/test_state.py`, `tests/test_state_bindings.py`, `tests/test_state_concurrency.py`, `tests/test_state_persistence_failures.py`, plus acquisition process-exit regressions in `tests/test_lifecycle_acquire.py` |
| Offline CI/workflow and development-command evidence | `tests/test_ci_workflow.py`, `tests/test_development_docs.py` |

Evidence not run and explicitly deferred: guest-script tests/execution (Step 2); installed-Hermes integration or provider registration; live DigitalOcean/API/cloud calls, credentials, and paid-resource evidence. The package smoke test is not any of those integration claims.

Task 7.2 is complete only. Tasks 7.3 and all other unchecked tasks remain unchanged; this is not an overall feature-completion or review/merge claim.
