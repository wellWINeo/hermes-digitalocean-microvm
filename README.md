# Hermes DigitalOcean MicroVM library

A standalone controller-side API and ownership library foundation for the DigitalOcean MicroVM API (not Droplets). **Step 1 only: this is not a usable Hermes backend and does not register a terminal provider.**

See [implementation plan](docs/PLAN.md). Each feature requires an OpenSpec specification, independent specification approval, implementation, independent code approval, verified checks, and a GitHub PR merged into main.

Security scope: remote command/file execution is not isolation of the complete Hermes control plane. The control plane must run as a dedicated restricted OS service; do not expose self-hosting secrets, Docker socket, or private-network access to the agent. No automatic local-shell fallback is permitted.

## Non-secret configuration contract

`MicroVMConfig` accepts only these fields; the image and region are required:

| Field | Accepted value | Default |
|---|---|---|
| `image` | OCI image reference, at most 2048 characters; tag or `sha256` digest allowed. Rejects URL syntax, userinfo/credentials, whitespace/control characters, query/fragment syntax and malformed references. | — |
| `region` | Lowercase alphanumeric region slug, 2–32 characters. | — |
| `cpu`, `memory_mib` | An exact supported pair: 1/2048, 2/4096, 8/16384 or 16/32768. Booleans and non-integers are rejected. | 1, 2048 |
| `idle_timeout_seconds` | Integer from 30 through 14400 inclusive. | 300 |
| `egress` | Tuple of at most 50 destination strings, normalized by the egress validator; no DNS lookup. | `()` |
| `capacity` | Integer from 1 through 16 inclusive. | 1 |

Egress accepts exact ASCII/punycode hostnames, leading-label wildcards (`*.example.org`) and canonical public IPv4 addresses only. Wildcards match subdomains, not the apex. Rules are lowercased, deduplicated and capped at 50; validation is syntactic and performs no DNS lookup. This is not DNS-rebinding or control-plane isolation: a permitted name may resolve differently later. Egress is proxy-dependent and HTTP(S)-only; the platform may provide registry allowances independently, and this client does not infer or add them. A domain allowlist is not a guarantee that DNS cannot point to private addresses.

Unknown keys fail rather than being ignored. VPC, attach/existing-VM, persistent/checkpoint, ingress, guest environment and allow-by-default settings are not configuration options. Credentials are not accepted in this object; provide them only through the separately injected controller-side credential source when that later API functionality is used. Image architecture and entrypoint compatibility cannot be established by local syntax validation.
