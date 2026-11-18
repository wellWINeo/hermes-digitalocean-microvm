# Step 1: independent verification after first full-code-review fixes

## Status and scope

The `microvm-api-lifecycle` specification was independently approved by GLM with zero blockers at commit `052d07a8d3c331baa470c75b6b5c37801a1be361`. The approved proposal, design and both delta specifications remain byte-identical; task checkboxes are implementation progress only.

This is the API/ownership library, **not yet a Hermes terminal backend**. No plugin was enabled on the running Hermes instance. No DigitalOcean resource was created, no live API smoke was run, and no guest-script or installed-Hermes provider integration is claimed. Fresh full GLM code review and GitHub PR/CI/merge remain exit gates.

Implementation and regression changes were made by fresh Pi `openai-codex/gpt-6-luna` sessions with thinking `medium`, following the owner's explicit provider-route authorization. The model and independent GLM review gates were not substituted. The coordinator independently inspected checkpoint differences, reproduced failures and ran the checks below.

## Final independent checks

- Full offline pytest run: **229 passed, 0 failed, 0 errors, 0 skipped**, in **112.58 seconds**. JUnit testcase count independently agrees with the summary.
- Three existing Python 3.12 `fork()` deprecation warnings remain in controller-crash fixtures that start a process while a local HTTP-server thread exists. These are not hidden or reclassified as failures; they do not establish crash safety beyond the exercised cases.
- `uv run ruff check src tests`: passed.
- `uv run ruff format --check src tests`: passed; 37 files checked.
- `git diff --check`: passed.
- `uv build`: built source distribution and wheel from the final source.
- Fresh `uv pip install --no-deps --target .test-state/step1-final-v2-wheel-install ...whl`: passed. An isolated Python invocation asserted that the package and six implementation modules were imported from this installed wheel target, not the editable checkout. Importing these modules did not import Hermes. Literal familiar-image controls also passed against the installed package.
- `openspec validate --all --strict --no-interactive`: one change passed, zero failed.
- All test temporary directories, build output and smoke-install targets were beneath repository `.test-state/`, with `TMPDIR`, `TMP` and `TEMP` set there. Application tests remained offline/loopback; dependency installation is not live DigitalOcean API evidence.

Final full-test command:

```sh
TMPDIR="$PWD/.test-state" TMP="$PWD/.test-state" TEMP="$PWD/.test-state" \
  timeout --signal=TERM --kill-after=15s 180s uv run pytest \
  --basetemp="$PWD/.test-state/coordinator-step1-final-v2" \
  --junitxml="$PWD/.test-state/step1-final-v2.xml" -q
```

## Regression evidence after GLM round 1

The older `IMPLEMENTATION-EVIDENCE.md` remains historical evidence, not a claim that its earlier counts describe this candidate. It was preserved byte-for-byte during these focused sessions. Below are independently reproduced behavioral failures on unchanged production, followed by frozen-test production-only fixes:

- DELETE retry minima: four real-HTTP failures exposed ignored `Retry-After`/missing delay before replay; the correction retained fresh exact-ID observation before any replay.
- Resume retry minima: huge numeric seconds and future HTTP-date headers produced three failures showing forbidden additional POSTs. The corrected shared parser stops when the requested minimum exceeds the remaining deadline instead of clipping it into an early retry.
- Busy DELETE 400: creating/running observations produced three failures; bounded retries now use documented observed states and retain unknown/malformed cases as pending.
- Account capacity: a real create POST occurred despite a full provider account limit; the corrected preflight and atomic reservation enforce the minimum configured/provider capacity. The same concurrent race test failed against isolated exact pre-fix source and passed against corrected source, without reverting the working checkout.
- Returned security policy: fresh acquisition cases reject contradictory complete GET policy/telemetry without revoking exact-ID cleanup authority; valid complete empty/nonempty allowlists and unexposed optional fields remain green controls.
- Transitional policy: **2 failed, 10 passed** before the guard-order fix. A contradictory creating/resuming GET followed by a running GET with omitted optional policy incorrectly returned an `OwnedHandle`. With regression bytes frozen, moving the existing validator immediately after identity verification in both acquisition loops made **23 focused checks pass**. Recovered ownership remains available for explicit exact-ID cleanup even when cleanup GET exposes bad policy again; fresh failed acquisition retains its existing automatic cleanup behavior.
- Polling backoff: **4 failed, 11 passed** before the fix. Actual sleep histories were fixed one-second intervals instead of `0.25, 0.5, 1, 2, 2`; shortened shared-deadline cases slept `0.6` instead of `0.25, 0.35`. Per-operation capped exponential delays fixed both paths without resetting shared budgets; **50 focused checks passed** independently.
- OCI familiar names: independently reproduced constructor rejection of valid `my.app` / `my.app:1.0`, then `localhost` / `localhost:1.0`. Separate test-only RED and production-only GREEN passes preserved literal inputs and retained qualified-registry controls. Registry inference now requires a slash-separated repository component; the last config/payload/preflight check passed **32 tests**. Broader OCI grammar compatibility remains for the full reviewer to assess against the bounded contract; this is not a claim of a universal Docker reference parser.

The first attempted final suite exposed two obsolete legacy polling expectations (**224 passed, 2 failed**), not new test-first evidence. A separate tests-only pass aligned the old fixed-delay assertion, made the named deadline fixture exercise a genuinely shortened deadline, and retained the former 100-attempt coverage as a separate green control. Both relevant modules then passed **20 tests**; the subsequent final complete run produced the 229-pass result above.

## Review and operational boundaries

- The first full GLM code review was `REQUEST_CHANGES`; this report is independent test evidence, **not** a replacement approval. A fresh review must inspect the complete current base-to-candidate diff, not only the fixes or an old staged snapshot.
- Scope/secret scanning found no known credential patterns or matches for credential-bearing environment values, no unexpected empty files/symlinks, and no dangerous source eval/shell/deserialization patterns. The deliberately empty `py.typed` marker is expected. Such scans are bounded checks, not proof that arbitrary secrets cannot exist.
- Mentions of the forbidden system temporary directory are policy text and explicit rejection/negative tests, not project-generated storage there.
- Provider-returned fields are synthetic/document-derived local fixtures unless explicitly recorded otherwise. Create-only ingress cannot be proven by GET; absent optional policy fields are not fabricated read-back evidence.
- Ownership records remain required for cleanup. Discovery by name/tags never authorizes adoption or deletion. Ambiguous creation, token rotation, persistence uncertainty and unconfirmed deletion can require operator intervention; no live recovery or cloud security guarantee is inferred from the offline suite.
- At this local verification handoff, GitHub CI had not run for the candidate. Its workflow is offline-only, uses read-only contents permissions and repository scratch, and contains no cloud credential/live job. The coordinator must verify its actual run and the exact remote PR head before merging.
