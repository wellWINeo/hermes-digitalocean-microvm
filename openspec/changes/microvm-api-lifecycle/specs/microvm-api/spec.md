# Spec Delta

## Purpose

Provide a controller-side, secret-safe and bounded DigitalOcean MicroVM API foundation without claiming Hermes terminal execution support.

## ADDED Requirements

### Requirement: Explicit network and paid-operation authorization
The system SHALL perform no network access during import, configuration validation or availability checks. Production API access MUST require explicit network authorization. Create and resume MUST additionally require explicit paid-operation authorization, defaulting to false; credentials alone MUST NOT authorize either. Cleanup authorization SHALL remain usable without paid-operation authorization.

#### Scenario: Token presence does not authorize spending
- **WHEN** a credential is available but paid operations are not explicitly authorized
- **THEN** create and resume fail before any request, while separately network-authorized owned cleanup remains possible

#### Scenario: Offline construction
- **WHEN** configuration is loaded or package availability is checked
- **THEN** no credential is fetched and no network call is attempted

### Requirement: Validated non-secret configuration
Configuration SHALL accept explicit OCI image, region, supported CPU/MiB pair, idle timeout, egress allowlist and bounded local ownership capacity. It MUST reject unknown or unsupported settings, secrets, URL-embedded credentials and non-positive or excessive limits. VPC, checkpoint, attach, persistent modes, guest environment passthrough and security weakening MUST be rejected rather than ignored.

#### Scenario: Reject unsafe modes and malformed settings
- **WHEN** configuration requests VPC, an existing VM ID, persistence, egress allow-by-default, ingress, guest environment, invalid CPU/memory pairing, or credentials in the image reference
- **THEN** validation fails locally with a non-secret field-specific error and no API access

#### Scenario: Supported minimal configuration
- **WHEN** explicit image and region are supplied without optional overrides
- **THEN** CPU/memory default to 1/2048, idle timeout to 300 seconds, egress to an empty allowlist, and local owned-resource capacity to one

### Requirement: Capability and size preflight
Before every fresh create the system MUST fetch and validate options. It SHALL require unambiguous boolean enabled=true entries for exec_pty, file_transfer and egress_policy, and a matching available size/region. It MUST reject missing or malformed required limits and idle timeout above max_idle_timeout_seconds, without clamping. Account limits SHALL be advisory ceilings, never claimed as a race-free account quota reservation.

#### Scenario: Capability absent or disabled
- **WHEN** any required feature is missing, duplicated, malformed or disabled, including file_transfer on a trial account
- **THEN** no POST create occurs and the unavailable capability is reported safely

#### Scenario: Invalid resource choice
- **WHEN** options have no available matching region/size, inadequate per-resource memory/disk ceilings, exhausted local reservations against max_total_count, or a lower idle-timeout maximum
- **THEN** create fails before POST without silently changing the selected resources

### Requirement: Explicit immutable security payload
Every create SHALL explicitly set networking=public, ingress=false, auto_resume=true, auto_pause.idle_timeout, insights_enablement metrics=false/logs=false/traces=false and egress_policy default_action=deny with rules and empty credentials. Source MUST be oci_ref. Environment, VPC, checkpoints, extra ports, URL/access-token creation and egress secrets SHALL NOT be sent. Names/tags MUST contain no raw user, profile or session identifiers.

#### Scenario: Exact security defaults
- **WHEN** a create request is prepared with no egress destinations
- **THEN** its payload contains an explicit deny policy with rules=[] and credentials=[], all three telemetry fields false and ingress=false, independent of service defaults

#### Scenario: Documentation-shaped allowlist
- **WHEN** the allowlist contains api.example.com, *.example.org and 8.8.8.8 (serialization only; no connection to those destinations)
- **THEN** rules are exactly domain, domain and ip objects respectively, with at most 50 rules and no inferred package-service allowances

### Requirement: Egress validation and truthful isolation boundary
The system SHALL accept only exact hostnames, leading-label wildcard hostnames and exact public IPv4 destinations. It MUST reject URLs, ports, paths, CIDRs, IPv6, malformed wildcards, localhost, private/link-local/reserved IPs and known metadata names. Documentation SHALL explain proxy-dependent HTTP(S)-only egress, automatic registry allowances, wildcard non-apex matching, and that this is not full control-plane or DNS-rebinding isolation.

#### Scenario: Reject private-service escape configuration
- **WHEN** a destination is 127.0.0.1, 169.254.169.254, a private IPv4, localhost, metadata.google.internal, a CIDR, or a URL with credentials
- **THEN** validation rejects it without DNS or other network probes and without echoing credential-bearing input

### Requirement: Controller-only credential and safe failure surfaces
The management credential SHALL be fetched only through an injected controller-side source for authorized requests and sent only as the Authorization header to the fixed API origin. It MUST NOT enter config, state, names/tags, guest material, subprocesses, logs or exception text. Public exceptions and representations MUST omit raw headers/bodies, provider messages, URLs with sensitive data and chained transport exceptions.

#### Scenario: Malicious response echoes the credential
- **WHEN** an HTTP error body, failure_reason, response header or transport exception contains a sentinel credential
- **THEN** returned errors, str/repr, formatted tracebacks, logs and persisted state exclude the sentinel and raw provider text

#### Scenario: Credential injection is inert offline
- **WHEN** offline tests inject a fictional credential source or a credential source that raises
- **THEN** tests can verify request authorization and sanitized failure behavior without reading controller credential files or environment secrets

### Requirement: Restricted HTTP contract
Production transport SHALL use verified TLS only to https://api.digitalocean.com with no redirects, ambient proxies or alternate origin configuration. Only options/list, exact-ID get/create/resume/delete operations SHALL be exposed in Step 1. Resource IDs MUST be validated as bounded opaque path segments. Test transport injection SHALL NOT be a production configuration escape hatch.

#### Scenario: Redirect or path injection
- **WHEN** a response redirects off-origin or an ID contains slash, dot traversal, percent escapes, query delimiters or control characters
- **THEN** the operation fails safely without forwarding credentials or issuing an injected request

#### Scenario: Deferred operations
- **WHEN** Step 1's public interface is inspected
- **THEN** it exposes no exec, file-transfer, pause, attach, shell execution, provider registration or streams capability

### Requirement: Finite transport and pagination budgets
Each operation SHALL have a monotonic absolute deadline. Hard ceilings SHALL be 10 seconds connect, 30 seconds per request, 180 seconds lifecycle, 60 seconds reconciliation, 100 HTTP attempts per operation, 1 MiB JSON request/response and 32 KiB response headers. Pagination SHALL use at most 10 pages of 100 items, enforce item/byte bounds, and never follow server-provided URLs. Incomplete results MUST be explicit, not interpreted as absence.

#### Scenario: Oversized or slow response
- **WHEN** headers/body exceed the cap, Content-Length is absent or false, or a server trickles bytes beyond the absolute deadline
- **THEN** transport stops within budget, closes the connection and returns a sanitized bounded failure without an unbounded background request

#### Scenario: Incomplete enumeration
- **WHEN** pagination repeats, has malformed links/meta, exceeds ten pages or the shared attempt/deadline budget
- **THEN** discovery reports incomplete enumeration and does not infer no VM exists

### Requirement: Method-aware bounded retries
Safe reads and documented idempotent resume/owned DELETE SHALL use at most three attempts per individual request for transport failures, 429 and 502/503/504. Retry delays MUST honor valid Retry-After seconds or HTTP-date without exceeding the shared deadline; absent/invalid headers use bounded backoff. Create MUST be sent at most once per durable intent, regardless of failure status. No generic POST or exec retry policy SHALL exist.

#### Scenario: Retry-After exceeds remaining budget
- **WHEN** a retriable response requests a wait longer than the remaining deadline
- **THEN** no early retry is sent and a bounded retry-budget failure is returned

#### Scenario: Ambiguous create response
- **WHEN** create times out, disconnects, receives 429/5xx, or returns malformed success data
- **THEN** no replacement POST is issued and lifecycle receives an uncertain outcome for durable recovery

#### Scenario: Non-retriable failure
- **WHEN** a read returns 401, 403, malformed JSON, invalid schema or a non-retriable 4xx
- **THEN** it fails without a retry, while GET 404 is handled only by the lifecycle context that requested it

### Requirement: Owned mutation retry confirmation
Automatic retry of resume or DELETE SHALL return through lifecycle identity checks, not replay in a generic transport loop. DELETE outcomes MUST be observed with exact-ID GET before another DELETE; a retried resume MUST first observe the exact owned VM and avoid another POST if already running. All observations and retries SHALL share the same budgets.

#### Scenario: Resource changes between mutation attempts
- **WHEN** a retriable mutation failure is followed by exact-ID GET showing identity mismatch, confirmed absence or the completed target state
- **THEN** no blind mutation replay occurs and lifecycle returns the appropriate conflict, deleted or running outcome

### Requirement: Document-derived offline evidence
Tests SHALL include exact request fixtures and documented response-field fixtures pinned to official source snapshots, unit/security regressions, and real loopback HTTP server tests through the real transport. CI SHALL use only fictional credentials and loopback API traffic, never live cloud calls. Documentation MUST distinguish document-derived, mocked, local HTTP, installed-Hermes and live evidence.

#### Scenario: Contract suite without cloud authorization
- **WHEN** the full PR test suite runs with outbound API access denied and no real credentials
- **THEN** tests and lint pass using injected state/clock/credentials and loopback servers, and no live or Hermes integration success is claimed
