# Spec Delta

## Purpose

Make ephemeral MicroVM lifecycle operations recoverable across controller crashes while preventing foreign-resource deletion and cross-session reuse.

## ADDED Requirements

### Requirement: Private durable profile authority
Ownership state SHALL live beneath an explicitly resolved controller profile state root, never /tmp. Directories MUST be owner-only 0700 and files 0600, with atomic durable writes. The system MUST reject symlink traversal, foreign ownership, unsafe existing permissions, malformed/oversized state and unsupported schema versions before mutation. Local state is authority only inside the trusted controller account boundary.

#### Scenario: Unsafe state path
- **WHEN** a state ancestor or file is a symlink, state escapes its root, or an existing state object is writable by another user
- **THEN** the operation fails closed before any cloud mutation without repairing or following the unsafe object

#### Scenario: Persistence failure
- **WHEN** durable intent cannot be written before create or known-ID state cannot be persisted afterward
- **THEN** no create is sent in the first case; in the second, a sanitized recovery failure retains the known exact ID in the operation result without claiming successful acquisition

### Requirement: Opaque namespace and credential binding
The system SHALL derive bounded opaque profile/session keys rather than interpolate raw identifiers into paths or API names/tags. Session identifiers MUST be nonempty strings of at most 1024 UTF-8 bytes. State authority MUST be bound to an opaque credential fingerprint and profile identity; switching credentials or profiles SHALL NOT silently inherit prior authority. Management credentials MUST NOT be persisted.

#### Scenario: Traversal-like session identifier
- **WHEN** a valid-length session identifier contains slashes, dot segments, Unicode or personal-data-like text
- **THEN** it maps to a fixed-length opaque session key inside the state root and none of the raw text appears in names/tags or persisted records

#### Scenario: Different credential or profile
- **WHEN** a worker presents another profile identity or credential binding for an existing ownership record
- **THEN** get/resume/delete/reuse under that record are refused, not retagged or adopted

### Requirement: Exclusive session control and bounded capacity
One controller worker SHALL hold exclusive control of a session for the lifetime of its acquired handle. Cross-process profile locking MUST atomically reserve capacity before create; default capacity is one and the configurable hard maximum is 16. Pending, uncertain, owned and cleanup-pending resources MUST count against capacity. Locks SHALL be bounded and released on process death, but reservations MUST survive it.

#### Scenario: Concurrent workers on one session
- **WHEN** another worker holds the session handle
- **THEN** acquisition fails with a bounded busy outcome and sends no create or destructive operation

#### Scenario: Concurrent sessions at capacity
- **WHEN** two workers compete for the final profile reservation
- **THEN** only one can reserve it and the other performs no create; restart does not erase unresolved reservations

### Requirement: Intent precedes non-idempotent creation
The system SHALL durably record a unique random create intent, opaque session key, generated name/tags and non-secret request fingerprint before sending POST. A valid 201 response MUST bind its exact ID durably before polling or returning a handle. One intent SHALL permit at most one POST across retries and restarts. Failure after dispatch without a trustworthy response MUST remain uncertain, never silently release capacity.

#### Scenario: Crash around dispatch
- **WHEN** the controller crashes after intent persistence but before a valid exact ID is durably recorded, even if POST might not have been sent
- **THEN** restart treats the intent as uncertain and does not send create again

#### Scenario: Create returns wrong identity
- **WHEN** a create response is missing its ID, has malformed fields or contradicts the requested name/region/source/size/ownership markers
- **THEN** acquisition fails without replay, retains the intent for recovery, and never deletes an unverified resource

### Requirement: Ephemeral owned acquisition and restart recovery
Acquisition SHALL return only the exact recorded owned MicroVM in running state, for the same profile/session/credential binding and immutable configuration fingerprint. A recorded paused VM SHALL require paid-authorized resume and exact-ID GET confirmation. Repeated acquisition MUST NOT create duplicates. Changed configuration, missing VM or previously deleted session SHALL require explicit new-session intent, not automatic recreation or arbitrary attach.

#### Scenario: Recover a running session
- **WHEN** the prior worker has exited and a valid record identifies a running VM whose identity matches
- **THEN** a new worker can acquire the same session under its exclusive lock without POST create

#### Scenario: Recover a paused session
- **WHEN** the exact recorded VM is paused
- **THEN** it is returned only after authorized resume and GET confirms running; without paid authorization it stays paused and acquisition fails safely

#### Scenario: Configuration changed or VM disappeared
- **WHEN** a recorded session has a different immutable configuration fingerprint or exact-ID GET returns 404
- **THEN** acquisition reports conflict or missing status and sends no replacement create

### Requirement: Finite lifecycle state handling
Lifecycle SHALL bound all waits by the shared operation deadline and attempt budget. Creating/resuming/pausing SHALL poll exact IDs; running is the only acquisition success. Failed, unknown, terminating, terminated, malformed and unexpected states MUST produce explicit outcomes, not successful handles. Acquired-resource authority MUST remain recoverable on timeout or failure, and acquisition failure cleanup MUST be attempted only for verified owned IDs within remaining budget.

#### Scenario: Provisioning never completes
- **WHEN** GET remains creating until the 180-second lifecycle ceiling or shared request budget is exhausted
- **THEN** acquisition reports timeout with recoverable state and no unbounded cleanup loop or replacement VM

#### Scenario: Failed provisioning
- **WHEN** a verified owned VM enters failed state
- **THEN** acquisition fails, bounded owned cleanup is attempted if budget allows, and any unconfirmed deletion remains cleanup-pending without exposing raw failure_reason

### Requirement: Ambiguous create reconciliation is non-authorizing
Recovery of an uncertain intent SHALL use bounded read-only candidate discovery and exact comparisons after server substring/tag filtering. No candidate found, one candidate or multiple candidates MUST all remain explicit unresolved outcomes: name/tag/config matches alone MUST NOT grant ownership, auto-attach, delete or permit another create for that session. Incomplete discovery MUST be reported as incomplete.

#### Scenario: One plausible orphan
- **WHEN** discovery finds exactly one VM matching the persisted random intent markers, generated name, region, size and source
- **THEN** recovery returns its bounded exact-ID candidate descriptor but keeps the intent uncertain and performs no resume/delete/adoption

#### Scenario: Empty or ambiguous candidate list
- **WHEN** discovery returns zero or multiple exact candidates, or a pagination bound is reached
- **THEN** recovery reports not-found-unresolved, ambiguous or incomplete respectively, keeps the reservation and does not replay POST

### Requirement: Destructive authority requires recorded exact identity
Delete and resume SHALL require a durable exact-ID ownership record plus a fresh exact-ID GET verifying ID, generated name, random intent ownership marker, region, source and size. An arbitrary ID or a tag/name match alone MUST NOT authorize mutation. Identity mismatch SHALL quarantine the record and preserve capacity; lookup failures MUST NOT be treated as permission to delete.

#### Scenario: Foreign VM with matching tag
- **WHEN** a list candidate or caller-supplied ID has a matching profile/session tag but no exact durable ownership binding
- **THEN** no destructive request or resume is sent

#### Scenario: Recorded identity has changed
- **WHEN** GET of a recorded ID has different identity markers or immutable fields
- **THEN** mutation is refused and ownership conflict is retained for operator attention

### Requirement: Deletion requires exact-ID absence confirmation
Cleanup SHALL be idempotent and target only a verified exact ID. DELETE 204, 404, timeout or disconnect MUST be followed by bounded exact-ID GET; only GET 404 confirms deletion and releases capacity. Creating/checkpoint-busy 400 responses SHALL trigger bounded observation and retry, not generic 400 retries. Terminated state, auth errors and exhausted budgets MUST NOT count as confirmed absence.

#### Scenario: Delete accepted but resource remains
- **WHEN** DELETE returns 204 and GET still returns the VM, including terminated state
- **THEN** cleanup remains pending and polls within budget without reporting success or releasing its reservation

#### Scenario: Lost DELETE response
- **WHEN** DELETE response is lost but subsequent exact-ID GET returns 404
- **THEN** cleanup records confirmed deletion and releases capacity without selecting another VM

#### Scenario: Resource already absent
- **WHEN** cleanup of a valid exact-ID record receives GET 404 before DELETE
- **THEN** it records confirmed absence without issuing DELETE, and subsequent cleanup is an offline success

#### Scenario: Authorization denied or busy persists
- **WHEN** GET returns 401/403, or DELETE remains busy until the deadline
- **THEN** cleanup reports a sanitized pending/error outcome, preserves exact ownership state and does not claim storage billing has stopped

### Requirement: Durable cleanup failure visibility
Cleanup-pending and uncertain records SHALL survive handle release, restart and errors. Successful cleanup MUST retain a bounded tombstone preventing accidental same-session recreation. Recovery inspection SHALL return only bounded non-secret descriptors and never act as an automatic tag-based janitor. State exhaustion MUST fail closed, not evict unresolved authority.

#### Scenario: Restart after cleanup failure
- **WHEN** deletion could not be confirmed before the worker exits
- **THEN** restart can inspect and retry only the recorded exact owned ID with network authorization, without requiring create/spend authorization

#### Scenario: Bounded state storage
- **WHEN** a profile reaches 1024 session records or a record exceeds 16 KiB
- **THEN** new state creation or unsafe parsing fails explicitly without deleting records or billable resources

### Requirement: Offline ownership and crash evidence
The implementation SHALL test concurrent processes, durable state failures, restart boundaries, cross-profile/session/credential rejection, ambiguous create and cleanup uncertainty using injected filesystem roots and no real credentials. Test scratch and generated guest paths MUST NOT use /tmp. Step 1 SHALL generate no guest scripts or guest scratch paths.

#### Scenario: Independent-process race and restart
- **WHEN** local tests race workers and kill one after durable intent or delete-pending persistence
- **THEN** the surviving/restarted worker respects locks and reservations, does not duplicate POST create, and never deletes foreign IDs
