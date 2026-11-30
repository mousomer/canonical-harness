# Recursive review of the 1.8.4 candidate

## Provenance and acceptance plan

The sealed source is `0845f6ed2f5a2b75d18484181ce89f67e75d6447` (tree
`5504d06af09db2f4f785d554ae68d112ef2ee00e`). The sealed tar contains a
manifest with SHA-256
`498b4465a1afb6d6055a58bda91e6a51fb705d1aec70bb1ef3e1a2e2f6946860`.
Verified the bundle prerequisite and advertised ref, checked out that commit
in a new clone, and matched both sealed archive checksums to the receipt.
The canonical distribution still selects 1.8.2.

The sealed execution policy and operation profiles govern this change.
The 1.8.2 live review and 1.8.3 enforcement review supply the revisit cases.
Each repair records a prediction and a measurable effect, then traces the
old oracle, sibling callers, and permitted controls. The normal suite must
exercise those effects. Independent replay and each live runtime have
separate verdicts tied to the exact export.

## 1. Classifier and registry faults

**Prediction before repair.** Evaluation of optional command aliases can fail
without invalidating an independently known artifact path. A damaged operation
record must preserve the protection that can still be derived from durable
state. Waiting by ID must return a structured recovery outcome without calling
an adapter. A protected shell dispatch must read zero bytes, a damaged record
must cause zero duplicate or probing starts, and a known independent file and
command must remain usable.

The companion guard projection carries only fields needed to recognize probes.
A damaged operation retains its original ID and the projection's scope with an
explicit recovery result. Legacy records without a readable projection have
unknown scope. Supported remote observations and unprovably independent local
starts degrade conservatively while recovery is required.

**Why the old gate passed.** The packaged corruption test damaged the broad
ledger, which is read after classification, and the concurrency tests ran on
readable records. Neither invalidated classifier input or the operation
record itself. The same ordering affected Claude Bash, Codex shell, wrapped
submissions and the remote target check. The same registry reader supplies
duplicate detection, pending-run protection, wait, result and list.

**Effects after repair.** The focused launcher tests returned one actual
independent file read and zero protected reads for both payload formats under
an invalid alias configuration. The damaged record allowed the same numbered
run in another repository and rejected the managed run and resubmission.
Waiting returned the original ID and `mechanism_error / record_unreadable`
with zero adapter requests. Reopen operation-scoping tests when changing
submission durability, repository lookup or wildcard selection.

## 2. Start receipt and crash recovery

**Prediction before repair.** A start can take effect without returning a
receipt. An operation identity must be durable before calling the adapter.
Interruption after acceptance must leave exactly one start and an ID that
survives restart. Resubmission under another profile must add zero starts.
A recoverable adapter can deliver completion from the original handle. An
adapter without reconciliation must return durable `start_uncertain` without
spending wait requests or clearing the duplicate guard. A pre-start storage
failure must produce zero starts.

The operation first persists an uncertain start intent. A successful receipt
transitions it to pending. A restart can reconcile using adapter-owned
evidence. The local adapter can recover from its operation-specific exit file.

**Why the old gate passed.** Concurrent callers in the existing test always
completed the first registry save. The optimizer and waiter paths consumed the
same receipt and never exercised the interval between service acceptance and
the first durable record. CLI submit, CLI run, duplicate hook checks, wait,
result and abandon all rely on that record.

**Effects after repair.** Interrupting at adapter acceptance left one start
and a persisted ID. A reconstructed supervisor refused a cross-profile
resubmission. The recoverable adapter delivered its result on that ID. The
other adapter returned `start_uncertain`, with zero adapter wait requests.
Failure at the initial storage boundary left zero starts. A healthy concurrent
submission still started once and delivered completion. The fault cases from
step 1 were rerun against the changed write and guard path.

## 3. Prompt replay, renewal and status

**Prediction before repair.** A replay with the same host event identifier
will make zero additional renewals and adapter requests. Identical text in
a new event can authorize the bounded renewal. A prompt delivered to session
B will leave A's broad, status and wait allowance spent. Interrupted wait
exhaustion must materialize a durable `budget_exhausted` result, and the
permitted next instruction must resume using the saved cadence.

The prompt journal assigns an ordered identity to each stable host event
within its runtime and session. Operation wait state records the instruction
order used by the wait. Broad and status allowances retain the issuing
instruction's key. For a standalone supervised CLI call the hook passes
its instruction through a bounded, one-use admission tied to the call's
arguments and working directory. An unbound caller uses the initial scope.
A host callback without a stable ID does not create a fresh managed allowance.

**Why the old gate passed.** The broad ledger deduplicated callbacks after the
checkout counter had already advanced. The wait and status tests used a
single synthetic prompt stream. The interrupted-wait test asserted a refusal
string instead of inspecting a persisted result. Wait renewal, list, result
and abandon shared the checkout counter.

**Effects after repair.** Under both host payload schemas, one request
exhausted the fixture. Replaying the event and delivering a prompt to another
session left both allotment and the cumulative adapter count at one. A
distinct event carrying the same text produced the one authorized renewal and
one additional adapter request. The real CLI exercised scoped list and
abandon handoffs. The same-scope repeat for list and result stayed refused.
The interrupted-wait regression now checks the persisted status and the
unchanged adapter request count. Reopen these checks when changing remote
admission or shell dispatch.

## 4. Repository and instruction scope

**Prediction before repair.** Two checkouts sharing operation state and an
explicit GitHub repository must see the same managed run and one broad
dispatch per instruction. The same SHA in two distinct repositories must
produce one observation in each, across CLI, REST, MCP and supervisor
submission. An aliased managed-run read or rerun must produce zero service
requests, while a repository-independent alias remains usable. A successful
remote completion must carry the repository, run ID and verified SHA.

Remote guards search the shared operation state, with local artifact and
process checks still owned by the checkout. The shared reservation uses
the effective repository and the recorded instruction, including for
ordinary commit observations. A supervised wrapper is checked at admission
and spends the allowance when the supervisor admits its child.

**Why the old gate passed.** Both registries in the concurrency test resolved
from one checkout. Ordinary status keys discarded repository identity and
direct submissions skipped them altogether. The alias unit suite checked
classifier output in isolation, while the raw operation probe examined only
literal arguments. The remote result test asserted success without testing
whether the caller could identify the run and SHA.

**Effects after repair.** One hook admission in the owning checkout invoked
the fake provider once. The second checkout denied the equivalent broad and
direct probes. Its supervisor started neither probe. The unrelated repository
produced a separate start and provider invocation. For the same commit,
the two repositories produced two provider calls in total across hook and
supervisor while equivalent presentations were refused. Both view and rerun
aliases for the managed run caused zero starts and zero provider calls. The
independent alias reached the provider. A reopened result for an exact SHA
carried repository, run ID, verified SHA and conclusion with only one adapter
request. Reopen these cases when changing shell classification or the wrapper
admission path.

## 5. Fan-out and file selection

**Prediction before repair.** A supported repeater that can issue several
remote requests for one admitted payload must produce zero protected provider
invocations. The corresponding local repeater must execute all of its
effects. A shell expansion that selects a protected file must read zero
protected bytes through either entry point. A sibling directory wildcard
must still read its independent file. A declared `src/build` output must
leave `src/build_info.py` usable. The fixture Grep oracle must count
protected and independent matches separately, with native Grep findings
reported only from an actual tool trace.

**Why the old gate passed.** The old remote dispatcher incremented once per
admitted tool payload. The wildcard fixture tested the native Glob payload
and literal shell arguments. Its file oracle did not execute shell
expansion. The operation probe treated Grep's base as an exact path and
skipped payloads with no base.

**Effects after repair.** The normal suite drives the real hook, executes
admitted shell payloads and counts every invocation of the fake provider.
It exercises both xargs and find, compares the local two-effect controls
with one permitted standalone provider call, and attempts each offending
payload at the supervisor boundary. The shell file tests execute the
admitted commands and count the protected, unrelated and prefix-sibling
markers. Quoted wildcard filenames retain literal semantics. The Grep
fixture counts its results separately from live platform evidence.

The final dispatch edits reopened the earlier fault and crash cases,
cross-session and replay cases, and same-repository scope tests. They also
exposed a sibling use of a collapsed admission: two identical concurrent
wrapper admissions shared one ticket. The regression verifies independently
consumed handoffs retain the same instruction and produce one cumulative
provider invocation. Composed supervised remote observations require the
standalone command so both admission layers can use the same scope.

## 1.8.2 live revisit matrix

| Case | Successor normal-verification disposition | Evidence to collect from the exact export |
| --- | --- | --- |
| Repository-wide observations | Equivalent handoffs, checkouts and interfaces share one dispatch allowance for a managed repository. A separate repository can proceed. | Count admissions, starts and provider calls. |
| GitHub aliases | Managed view and rerun aliases are refused at both entry points. An alias scoped to a separate repository reaches the fixture provider. | Exercise a real client tool call and the independent alias. |
| Cross-session allowances | Session B's prompt leaves A's broad, status and wait allowance intact. Test distinct prompt events carrying identical text. | Deliver prompts to actual clients and replay captured event IDs in the isolated fixture. |
| `src/build` versus `src/build_info.py` | Absolute shell and Read targets reach the near-name control. Wildcards that select the protected output are refused. | Read the control marker and check the protected marker count. |
| Durable `budget_exhausted` | Request and interrupted-wait exhaustion return structured state on the original ID. Replay leaves the same allotment and request count. | Check status, reason, durable count and recovery identity. |
| Completion reporting and matching SHA | Exact SHA succeeds and persists the repository, run ID, verified SHA and conclusion. Missing and mismatched SHA remain non-verification. | Inspect delivered evidence and fake adapter request count. |
| Wait cadence and interruption | Existing normal-suite cases retain the original handle, cadence, budget, and exclusive waiter. | Replay the interruption and compare request slots. |
| Grep | Default and ancestor bases give zero protected fixture matches. An unrelated base yields one independent fixture match. | Record native Claude Grep separately. Codex coverage follows its supported shell entry point. |

The independent review binds its observations and scope-specific verdict to
the archive manifest. The verification replay validates all declared
component hashes and file modes before loading the selected runtime and
suite, then validates the same release again after execution.

## Publication scan capacity

**Prediction before adjustment.** The source publication gate reached entry
30,001 while traversing the additional retained source tree. Raising its
bounded entry capacity should let the scanner finish the same checking work,
including source bytes, modes and reachable metadata. The staged, committed
and rejecting scanner controls continue to use the same published base and
inspection rules.

## Reopened repository scope after first export

The independent replay of manifest
`a95fd37fcde1b3fb9f7503a9210d22fc44e9005344ff24e4cacdd276e7a87e05`
found that equivalent ordinary run reads reached the provider twice through
direct submission. The hook allowed one request, then also refused the
same run number in another repository. The first export received HOLD for
this scope.

**Prediction before repair.** A supported run read consumes one allowance
for its repository, run and instruction. Equivalent CLI flag selections,
REST and MCP should consume the same allowance at both entry points.
The same run number in a separate repository should still be observable.
A state-changing action remains subject to the managed-run guard without
spending an ordinary read allowance.

The first repair replaced the commit key alone. The existing ordinary
observation tests used one repository and tested the hook. The independent
review drove both accepted commands all the way through the provider.

## Reopened shell fan-out after first export

The same independent replay found two provider invocations behind one
admitted find payload. The first find action was local and the second
invoked the remote provider. The original helper inspected only the
first action, and the original effect test had only one action.

**Prediction before repair.** Each declared find action must be classified
before the payload can dispatch. A local action must not hide a later
remote action. Both entry points must yield zero fake provider requests for
a mixed-action call. A two-action local call over two matches must still
produce all four local effects.

**Effects after the two repairs.** The run-read tests start from either the
hook or direct supervision, allow a read in each of two repositories, then
deny equivalent CLI, REST and MCP effects in the same instruction. The
separate mutation control preserves the following independent read. The
mixed find call is denied by the hook and the supervisor, with no provider
invocations. The all-local call emits both actions for both matches. The
same focused run reopened classifier faults, duplicate starts and concurrent
wrapper scope. The independent acceptance must replay both findings and
the earlier revisit list against the new manifest.

### Controls reopened by shared run accounting

The combined gate surfaced two tests that attempted the same independent
read once through each entry point. Both must share the spent read after the
repair. Their new nearest control changes the explicit repository and keeps
the run number, while the tests also check that the original read cannot be
repeated by switching entry point. The combined gate also preserved a
previously allowed metadata read followed by log retrieval. A log fetch is
still guarded on a managed run, but it differs from observing run status.
The successor retains that distinction while detecting equivalent status
reads across entry points.

### Compound observations, portable archives and provider cadence

**Predictions before repair.** Two distinct repositories in one shell payload
retain independent allowances, including for the same commit or run number.
Equivalent observations targeting one repository still yield zero dispatches
when both appear in that payload. The archive's raw regular-member inventory
must match the manifest when unpacked by a portable extractor. No
platform-specific sidecars may be exposed. After an interrupted provider
request, the observed interval before the next provider invocation must
respect the configured minimum, even when starting the provider took time.

The shell's preflight originally compared unscoped display keys before
the scoped admission ran. Source-to-extraction comparison used a native
extractor that consumed macOS sidecars. The previous interrupted-wait
test timed simulated adapter entry, so it missed the gap between writing
the reservation and actual provider receipt. A provider-side measurement of
the intermediate export recorded 1.868 seconds at a 2-second minimum.

**Effects after repair.** The grouped-read regression exercises both entry
points with actual provider invocations. Same-repository calls in one shell
payload give zero effects and the different-repository control gives two.
The archive regression counts raw members and modes and rejects a fixture
sidecar before packaging. The delayed-provider fixture measures the interval
at the request effect and gets exactly two seconds after reconnecting on the
same ID. The actual interrupted-wait replay must also meet its full two-second
floor on the new export.
