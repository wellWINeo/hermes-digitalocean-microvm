# Proposal

## Why

The repository has a plan and research but no executable MicroVM client or safe ownership boundary. Step 1 establishes a fail-closed, offline-testable API/lifecycle foundation before any Hermes terminal integration can create billable resources.

## What Changes

- Add validated non-secret configuration and an injected controller-only credential source; cloud access and potentially billable actions require explicit authorization, never presence of a token alone.
- Add bounded options/list/get/create/resume/delete HTTP contracts, capability and size preflight, explicit ingress/egress/telemetry payloads, sanitized failures and conservative retry rules.
- Add durable profile-scoped ownership, exclusive session control, bounded local capacity reservations, crash recovery and exact-ID deletion confirmed by GET. Ambiguous create remains visible and blocks replacement; candidate discovery never confers deletion authority.
- Bootstrap a small Python package, deterministic security/unit tests, real loopback HTTP contract tests, lint and offline-only PR CI during implementation. Preserve document-derived fixtures and source provenance separately from live evidence.
- Defer exec/files operations, provider registration, guest scripts/images, pause/persistence/attach, VPC/private connectivity, PTY/streams/hosted scopes, diagnostic CLI and live smoke to later steps. No local-shell fallback or claim that Step 1 is a terminal backend.

## Capabilities

### New Capabilities

- `microvm-api`: Validated controller configuration, secret-safe bounded HTTP contracts, options preflight and secure create payload.
- `microvm-ownership`: Durable profile/session authority, concurrency reservations, owned lifecycle, ambiguous-create recovery and verified cleanup.

### Modified Capabilities

None; the existing specification inventory is empty.

## Impact

Implementation will introduce only a standalone Python API/lifecycle package and its packaging, tests/fixtures, offline CI and development documentation. Public API use is limited to `/v2/microvms`, `/options`, exact-ID GET/DELETE and exact-ID `/resume`. Hermes core and installed research remain read-only; no provider installation, machine credentials, production configuration or cloud resources are changed by this proposal. Official reference contracts and SHA-256 pins are recorded in `design.md`; their local verification is not evidence of account compatibility. Implementation requires independent specification approval first.
