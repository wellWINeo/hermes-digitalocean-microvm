# Hermes DigitalOcean MicroVM backend

An external terminal-environment provider for Hermes Agent, targeting the DigitalOcean MicroVM API (not Droplets). **In development; not yet usable.**

See [implementation plan](docs/PLAN.md). Each feature requires an OpenSpec specification, independent specification approval, implementation, independent code approval, verified checks, and a GitHub PR merged into main.

Security scope: remote command/file execution is not isolation of the complete Hermes control plane. The control plane must run as a dedicated restricted OS service; do not expose self-hosting secrets, Docker socket, or private-network access to the agent. No automatic local-shell fallback is permitted.
