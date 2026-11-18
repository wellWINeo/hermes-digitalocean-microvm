# Project instructions

## Required cycle for EACH feature
1. Fresh Pi openai/gpt-6.1-sol writes OpenSpec proposal/design/delta specs/tasks, no code.
2. Fresh read-only Pi zai/glm-5.3 reviews specification. Explicit APPROVE, zero blockers required.
3. Pi openai/gpt-6-luna --thinking medium implements via test-first vertical slices (record RED then GREEN).
4. Fresh read-only Pi zai/glm-5.3 reviews full base-to-head diff, security, tests/spec compliance. Fix via Luna and re-review; approval only applies to exact diff.
5. Coordinator independently runs checks, inspects diff/secrets, opens PR, verifies remote head and CI, squash-merges, reads back merged PR/main.
6. Only then begin next feature. If GitHub blocked, stop after current feature local readiness; do not substitute a local merge for PR.

Pi agents: edit only this repo. No commits, pushes, merges, credential access, config changes or cloud resources. Coordinator owns Git/GitHub. Reviewer is read-only. No parallel edits to same checkout.

## Scope and safety
External Hermes provider; official registration, no core monkeypatches or local execution fallback. No production-server changes. Management token never enters guest env, scripts, CLI arguments, logs or repo. Probes are cheap and offline. Paid calls require explicit opt-in. Dedicated ephemeral session ownership by default; destructive cleanup only exact owned IDs, never tag/name alone. Bound every request/response/poll/retry/transfer. Never blindly retry ambiguous create/exec. Deny ingress; public networking with explicit deny-default egress. Reject missing security capabilities before create. No VPC/private selfhosting connectivity by default. No PTY, desktop/browser streams or hosted-scope support claims in MVP.
No /tmp storage (host or project-generated guest paths); guest scratch must be documented. Changelogs only docs/CHANGELOG.md or docs/changelog/<date>-<title>.md. Use fictional personal-data examples. Separate mocked tests, real local script tests, real installed-Hermes integration and live cloud evidence.

## Provider quota / reset policy for this project
The owner explicitly authorizes pausing on provider/model quota exhaustion, periodically checking for reset, and resuming the same workflow afterward. Do not substitute models, bypass quotas or proceed past an unapproved gate. Distinguish real quota/rate-limit errors from a model voluntarily returning incomplete work. Honor a provider-reported reset/Retry-After; if no reset is available, use a conservative 30-minute recheck interval, not a busy loop. On actual exhaustion, persist the current phase/branch/session and set up a durable scheduled retry through Hermes cron; ensure at most one implementation/review worker owns the checkout. Probe with a minimal request on the affected provider/model, avoid exposing credentials, and resume from the exact paused phase only after a successful probe. Report the pause and eventual resume only; never notify for individual quota checks, repeated quota failures or successful readiness probes. Use script-only checks that do not depend on the exhausted LLM, with empty stdout when unchanged and failure delivery local; prevent scheduler/provider-error notices from leaking into chat. A quota retry must not merge or skip review/testing. Do not create retry jobs until a real quota error occurs.

## Tooling and evidence
OpenSpec 2.1.0 on PATH. Load generated .agents/skills/openspec-* workflows. Validate: openspec validate --all --strict --no-interactive.
Installed Hermes source read-only: /home/o__ni/.hermes/hermes-agent (venv/bin/python).
Read-only research and raw docs: /home/o__ni/.hermes/cache/scratch/do-microvm/research.md and adjacent files. Latest upstream snapshot: upstream/REVISION and upstream/ paths there. Do not modify evidence. Research suggestions do NOT override security requirements (notably deletion by tag alone is insufficient).
