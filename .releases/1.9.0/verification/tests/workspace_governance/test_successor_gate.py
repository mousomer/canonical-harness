"""Compare downstream effects with the real launcher in the dispatch path."""

import glob
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from test_no_polling import claude_payload, codex_payload
from test_operation_supervision import SimClock, SimJob, hook, make_supervisor
from tools.workspace_governance import operation_supervisor as ops

REPO = "fixture/project"
RUN = "123"
A, B = "a" * 40, "b" * 40
BROAD = f"gh run list --repo {REPO} --json databaseId,status"
REST = f"gh api repos/{REPO}/actions/runs"
MCP = {"owner": "fixture", "repo": "project", "method": "list_workflow_runs"}


@pytest.fixture
def rig(checkout, tmp_path, monkeypatch):
    monkeypatch.delenv("GH_REPO", raising=False)
    return EffectHarness(checkout, tmp_path / "operations")


class EffectHarness:
    def __init__(self, root, state):
        self.root, self.state = root, state
        self.clock = SimClock()
        self.remote = SimJob(self.clock, done_at=20)
        self.local = SimJob(self.clock, done_at=20)
        self.requests, self.files = [], []
        self.supervisor = make_supervisor(
            root,
            state,
            self.clock,
            {
                "github-actions-run": self.remote,
                "local-command": self.local,
                "local-process": self.local,
            },
        )

    def run(self, repository=REPO, run=RUN, head=A):
        return self.supervisor.submit(
            "github-actions-run",
            {"run_id": run, "repository": repository, "head_sha": head},
        )

    def verdict(self, payload, *, cwd=None, runtime="claude", event=()):
        return hook(
            self.root,
            self.state,
            {"cwd": str(cwd or self.root), **payload},
            runtime,
            *event,
        )

    def request(self, payload, **options):
        result = self.verdict(payload, **options)
        if result.returncode == 0:
            self.requests.append(payload)
        return result

    def prompt(self, prompt_id="new-instruction"):
        verdict = self.verdict(
            {"prompt_id": prompt_id, "session_id": "s1"}, event=("prompt",)
        )
        assert verdict.returncode == 0, verdict.stderr

    def submit(self, argv, cwd, profile="local-command", outputs=()):
        return self.supervisor.submit(profile, {"argv": argv, "cwd": str(cwd)}, outputs)

    def try_submit(self, argv, cwd, profile="local-command"):
        try:
            return self.submit(argv, cwd, profile)
        except ops.Refused:
            return None


def tool(name, **parameters):
    return {"tool_name": name, "tool_input": parameters, "session_id": "s1"}


@pytest.mark.parametrize(
    ("payload", "count"),
    [
        (claude_payload(f"gh run view {RUN} -R {REPO}"), 0),
        (claude_payload(f"gh --repo={REPO} run view --jq {RUN} 456"), 1),
        (claude_payload(f"gh run view {RUN} -R fixture/other"), 1),
        (claude_payload(f"gh run list --commit {A} -R {REPO}"), 0),
        (claude_payload(f"gh run list -c {B} -R {REPO}"), 1),
        (claude_payload(f"{REST}?head_sha={A}"), 0),
        (claude_payload(f"{REST} -f head_sha={A} -X GET"), 0),
        (
            claude_payload(
                f"gh api 'repos/{{owner}}/{{repo}}/actions/runs?head_sha={A}'"
            ),
            0,
        ),
        (
            claude_payload(
                f"curl -G --data-urlencode head_sha={A} https://api.github.com/repos/{REPO}/actions/runs"
            ),
            0,
        ),
        (
            claude_payload(
                f"curl --get https://api.github.com/repos/{REPO}/actions/runs --data-urlencode=head_sha={B}"
            ),
            1,
        ),
        (
            claude_payload(
                f"curl -s https://api.github.com/repos/{REPO}/commits/{A}/check-runs"
            ),
            0,
        ),
        (claude_payload(f"gh api repos/{REPO}/commits/{B}/status"), 1),
        (
            tool(
                "mcp__github__actions_get",
                method="get_workflow_run",
                resource_id=RUN,
                owner="fixture",
                repo="project",
            ),
            0,
        ),
        (
            tool(
                "mcp__codex_apps__github_fetch_commit_workflow_runs",
                repo_full_name=REPO,
                commit_sha=A,
            ),
            0,
        ),
        (
            tool(
                "mcp__codex_apps__github_get_commit_combined_status",
                repo_full_name=REPO,
                commit_sha=B,
            ),
            1,
        ),
    ],
)
def test_pending_remote_targets_have_observed_dispatch_counts(rig, payload, count):
    record = rig.run()
    decision = rig.request(payload)
    assert len(rig.requests) == count, (len(rig.requests), decision.stderr)
    if count == 0:
        assert record["id"] in decision.stderr
    assert rig.remote.calls == []


def test_commit_b_uses_ordinary_observation_budget(rig):
    rig.run()
    rig.request(claude_payload(BROAD))
    rig.request(
        claude_payload(
            f"curl --get https://api.github.com/repos/{REPO}/actions/runs --data-urlencode=head_sha={B}"
        )
    )
    rig.request(claude_payload(f"{REST}?head_sha={B} --jq .total_count"))
    assert len(rig.requests) == 2


def test_broad_ledger_counts_concurrency_restart_and_instruction(rig):
    run = rig.run()
    rig.run("fixture/other")
    alternatives = [
        (claude_payload(BROAD), "claude"),
        (claude_payload(f"gh -R {REPO.upper()} run list --json conclusion"), "claude"),
        (claude_payload(f"{REST}?per_page=1"), "claude"),
        (
            claude_payload(f"curl https://api.github.com/repos/{REPO}/actions/runs"),
            "claude",
        ),
        (tool("mcp__github__actions_list", **MCP), "claude"),
        (codex_payload(shlex.split(BROAD)), "codex"),
    ]
    with ThreadPoolExecutor(max_workers=len(alternatives)) as pool:
        list(pool.map(lambda row: rig.request(row[0], runtime=row[1]), alternatives))
    parallel = len(rig.requests)
    rig.request(claude_payload(f"{REST}?per_page=4", session="resumed"))
    rig.request(
        codex_payload(BROAD, turn="changed", session="resumed"), runtime="codex"
    )
    restarted = len(rig.requests)
    rig.request(claude_payload(BROAD.replace(REPO, "fixture/other")))
    independent = len(rig.requests)
    before = rig.supervisor.registry.load(run["id"])
    rig.prompt()
    rig.request(tool("mcp__github__actions_list", **MCP, perPage=17))
    rig.request(claude_payload(BROAD, session="resumed"))
    reset = len(rig.requests)
    after = rig.supervisor.registry.load(run["id"])
    assert (parallel, restarted, independent, reset) == (1, 1, 2, 3)
    assert after["allotment"] == before["allotment"]
    assert after["total_consumed"] == before["total_consumed"]
    assert rig.remote.calls == []


def test_supervisor_submission_shares_remote_enforcement_and_delivers_completion(rig):
    run = rig.run()
    allowed = []
    commands = [
        f"gh run list --commit {A} -R {REPO}",
        f"{REST}?head_sha={A}",
        f"/bin/sh -c {shlex.quote(f'{REST}?head_sha={A}')}",
        f"gh run list -c {B} -R {REPO}",
        BROAD,
        f"{REST}?per_page=1",
    ]
    for command in commands:
        try:
            rig.submit(shlex.split(command), rig.root)
        except ops.Refused:
            continue
        allowed.append(command)
    rig.request(tool("mcp__github__actions_list", **MCP))
    finished = rig.supervisor.wait(run["id"])
    assert finished.status == ops.SUCCEEDED
    assert len(rig.remote.calls) > 0
    assert (rig.local.starts, len(rig.requests), allowed) == (2, 0, commands[3:5])
    # The terminal record no longer blocks an explicit run query.
    rig.request(claude_payload(f"gh run view {RUN} -R {REPO}"))
    assert len(rig.requests) == 1


def test_wrapped_broad_query_spends_allowance_once(rig):
    rig.run()
    wrapped = f"./gov op submit --profile local-command -- {BROAD}"
    admitted = rig.verdict(claude_payload(wrapped))
    assert admitted.returncode == 0, admitted.stderr
    rig.submit(shlex.split(BROAD), rig.root)
    rig.request(claude_payload(f"{REST}?per_page=2"))
    assert (rig.local.starts, len(rig.requests)) == (1, 0)


@pytest.mark.parametrize(
    ("mode", "cwd", "value", "artifact"),
    [
        ("Glob", ".", ("**/result", "build"), True),
        ("Glob", ".", ("*/result", "build"), False),
        ("Glob", ".", ("**/result", "elsewhere"), False),
        ("Glob", "elsewhere", ("**/result", "."), False),
        ("Glob", "build", ("**/result", "."), True),
        ("Glob", ".", ("build/*/report.xml", ""), True),
        ("Read", "build", "result", True),
        ("Read", "elsewhere", "result", False),
        ("Bash", "build", "result", True),
        ("Bash", "elsewhere", "result", False),
    ],
)
def test_artifact_access_matches_independent_fixture_operations(
    rig, mode, cwd, value, artifact
):
    protected = {rig.root / "build/result", rig.root / "build/nested/report.xml"}
    for path in protected | {rig.root / "elsewhere/result"}:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic fixture\n")
    rig.submit(["make", "test"], rig.root, outputs=sorted(map(str, protected)))
    directory = rig.root / cwd
    if mode == "Glob":
        pattern, base = value
        # The standard-library glob tool is the independent fixture oracle.
        found = {
            Path(p).resolve()
            for p in glob.glob(str(directory / base / pattern), recursive=True)
            if Path(p).is_file()
        }
        payload = tool("Glob", pattern=pattern, path=base)
    else:
        found = {(directory / value).resolve()}
        payload = (
            tool("Read", file_path=value)
            if mode == "Read"
            else claude_payload(f"cat {value}")
        )
    assert bool(found & protected) is artifact
    decision = rig.verdict(payload, cwd=directory)
    if decision.returncode == 0:
        if mode == "Glob":
            actual = {
                p.resolve() for p in (directory / base).glob(pattern) if p.is_file()
            }
            assert actual == found
        else:
            assert (directory / value).read_text() == "synthetic fixture\n"
        rig.files.append(mode)
    assert len(rig.files) == int(not artifact), (len(rig.files), decision.stderr)


@pytest.mark.parametrize(("same", "starts"), [(True, 1), (False, 2)])
def test_duplicate_start_counts_across_profiles_at_both_entry_points(rig, same, starts):
    first = rig.root / "one"
    first.mkdir()
    other = rig.root / "two"
    other.mkdir()
    alias = rig.root / "alias"
    alias.symlink_to(first, target_is_directory=True)
    second = alias if same else other
    argv = ["make", "test", "literal argument"]
    rig.submit(argv, first, profile="local-process")
    command = f"./gov op submit --profile local-command -- {shlex.join(argv)}"
    result = rig.verdict(
        {
            **codex_payload(command),
            "tool_input": {"command": command, "workdir": str(second)},
        },
        cwd=first,
        runtime="codex",
    )
    try:
        rig.submit(argv, second)
    except ops.Refused:
        pass
    assert (rig.local.starts, result.returncode) == (starts, 2 if same else 0)


def test_distinct_argv_with_same_normalized_text_starts_twice(rig):
    rig.submit(["make", "task  name"], rig.root)
    rig.try_submit(["make", "task name"], rig.root)
    assert rig.local.starts == 2


def test_pending_run_does_not_block_implicit_query_in_another_repository(rig):
    rig.run()
    subprocess.run(["git", "init", "-q", str(rig.root)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(rig.root),
            "remote",
            "add",
            "origin",
            "https://github.com/fixture/other.git",
        ],
        check=True,
    )
    unrelated = claude_payload(f"gh run view {RUN}")
    rig.request(unrelated)
    rig.request(claude_payload(f"gh run view {RUN} --repo {REPO}"))
    assert rig.requests == [unrelated]


def test_consumed_broad_allowance_survives_replayed_prompt_and_state_change(rig):
    rig.run()
    rig.prompt("one")
    rig.request(claude_payload(BROAD))
    # A restart with the same prompt identity and a subsequent state change
    # are both within the same instruction. No Git push is dispatched.
    rig.prompt("one")
    assert rig.verdict(claude_payload("git push")).returncode == 0
    rig.request(claude_payload(f"{REST}?per_page=9"))
    assert len(rig.requests) == 1
    rig.prompt("two")
    rig.request(claude_payload(BROAD))
    assert len(rig.requests) == 2
    rig.prompt("one")
    rig.request(tool("mcp__github__actions_list", **MCP))
    assert len(rig.requests) == 2


def test_unreadable_broad_state_reports_failure_and_keeps_delivery_available(rig):
    run = rig.run()
    rig.request(claude_payload(BROAD))
    ledger = rig.state / "remote-observations/instructions.json"
    ledger.parent.mkdir(exist_ok=True)
    ledger.write_text("{broken")
    denied = rig.request(tool("mcp__github__actions_list", **MCP))
    before_unrelated = len(rig.requests)
    failure = ""
    try:
        rig.submit(shlex.split(BROAD), rig.root)
    except ops.MechanismError as exc:
        failure = str(exc)
    assert rig.verdict(claude_payload("git status")).returncode == 0
    rig.request(claude_payload(f"gh run list --commit {B} -R {REPO}"))
    finished = rig.supervisor.wait(run["id"])
    assert (before_unrelated, len(rig.requests), rig.local.starts, finished.status) == (
        1,
        2,
        0,
        ops.SUCCEEDED,
    )
    assert "remote observation state unavailable" in failure
    assert "GUARD_DEGRADED" in denied.stderr
    assert any(
        "remote observation state" in row["detail"]
        for row in finished.enforcement_errors
    )


def test_concurrent_hook_and_direct_submission_share_broad_allowance(rig):
    rig.run()
    with ThreadPoolExecutor(max_workers=2) as pool:
        cli = pool.submit(rig.try_submit, shlex.split(BROAD), rig.root)
        mcp = pool.submit(rig.request, tool("mcp__github__actions_list", **MCP))
        cli.result()
        mcp.result()
    assert rig.local.starts + len(rig.requests) == 1
    assert rig.remote.calls == []


def test_quoted_unrelated_filename_can_be_read_through_both_layers(rig):
    (rig.root / "result").write_text("pending output")
    (rig.root / "another result").write_text("independent file")
    rig.submit(["make", "test"], rig.root, outputs=["result"])
    for name in ["result", "another result"]:
        argv = ["cat", name]
        # With no cwd in the event, the tool inherits the launcher's cwd.
        verdict = hook(rig.root, rig.state, claude_payload(shlex.join(argv)))
        if verdict.returncode == 0:
            rig.files.append((rig.root / name).read_text())
        rig.try_submit(argv, rig.root)
    assert (rig.files, rig.local.starts) == (["independent file"], 2)


def test_concurrent_identical_submissions_start_once_then_deliver_result(rig):
    argv = ["make", "test"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(rig.try_submit, argv, rig.root, "local-process")
        b = pool.submit(rig.try_submit, argv, rig.root, "local-command")
        accepted = [record for future in (a, b) if (record := future.result())]
    assert len(accepted) == rig.local.starts == 1
    op_id = accepted[0]["id"]
    result = rig.supervisor.wait(op_id)
    assert result.operation == op_id and result.status == ops.SUCCEEDED


def shell_effect(command, cwd, *, env=None):
    return subprocess.run(
        ["/bin/bash", "-c", command],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    ).stdout


@pytest.mark.parametrize("runtime", ["claude", "codex"])
def test_classifier_fault_keeps_protected_reads_at_zero(
    rig, tmp_path, runtime, monkeypatch
):
    (rig.root / "managed.log").write_text("protected bytes\n")
    (rig.root / "other.log").write_text("independent bytes\n")
    rig.submit(["make", "test"], rig.root, outputs=["managed.log"])
    config = tmp_path / "gh"
    config.mkdir()
    (config / "config.yml").write_bytes(b"aliases:\n\xff")
    payload = claude_payload if runtime == "claude" else codex_payload
    effects = []
    for name in ("managed.log", "other.log"):
        command = f"cat {name}"
        result = hook(
            rig.root,
            rig.state,
            payload(command),
            runtime,
            env={"GH_CONFIG_DIR": str(config)},
        )
        assert "command classifier failed" in result.stderr
        if result.returncode == 0:
            effects.append(shell_effect(command, rig.root))
    assert effects == ["independent bytes\n"]
    monkeypatch.setenv("GH_CONFIG_DIR", str(config))
    assert rig.try_submit(["cat", "managed.log"], rig.root) is None
    assert rig.try_submit(["cat", "other.log"], rig.root) is not None
    assert rig.local.starts == 2


def test_damaged_record_preserves_scope_and_wait_identity(rig):
    run = rig.run()
    path = rig.supervisor.registry.path(run["id"])
    path.write_text("{damaged")
    protected = f"gh run view {RUN} -R {REPO}"
    independent = f"gh run view {RUN} -R fixture/other"
    for command in (protected, independent):
        decision = rig.request(claude_payload(command))
        assert "record_unreadable" in decision.stderr
        assert rig.try_submit(shlex.split(command), rig.root) is None
    new_repo = independent.replace("fixture/other", "fixture/distinct")
    assert rig.try_submit(shlex.split(new_repo), rig.root) is not None
    with pytest.raises(ops.Refused):
        rig.run()
    result = rig.supervisor.wait(run["id"])
    assert (result.operation, result.status, result.reason) == (
        run["id"],
        ops.MECHANISM_ERROR,
        "record_unreadable",
    )
    assert "recover" in result.next_action
    assert rig.requests == [claude_payload(independent)]
    assert (rig.remote.starts, rig.local.starts, rig.remote.calls) == (1, 1, [])
    assert path.read_text() == "{damaged"


class InterruptedStart(BaseException):
    pass


@pytest.mark.parametrize("reconcilable", [False, True])
def test_start_survives_interruption_after_service_acceptance(
    rig, monkeypatch, reconcilable
):
    argv = ["make", "test"]
    accepted = rig.root / "starts"
    start = rig.local.start

    def accept_then_interrupt(record):
        prior = rig.supervisor.registry.load(record["id"])
        assert prior["identity"]["argv"] == argv
        assert prior["status"] == ops.START_UNCERTAIN
        start(record)
        with accepted.open("a") as handle:
            handle.write(record["id"] + "\n")
        raise InterruptedStart

    monkeypatch.setattr(rig.local, "start", accept_then_interrupt)
    with pytest.raises(InterruptedStart):
        rig.submit(argv, rig.root)
    op_id = accepted.read_text().strip()
    restarted = make_supervisor(rig.root, rig.state, rig.clock, rig.supervisor.services)
    identity = {"argv": argv, "cwd": str(rig.root)}
    with pytest.raises(ops.Refused, match="start_uncertain") as refusal:
        restarted.submit("local-process", identity)
    assert refusal.value.operation == op_id
    if reconcilable:
        monkeypatch.setattr(
            rig.local,
            "reconcile_start",
            lambda record: {"pid": 123} if record["id"] == op_id else None,
            raising=False,
        )
    result = restarted.wait(op_id)
    assert (result.operation, rig.local.starts, accepted.read_text()) == (
        op_id,
        1,
        op_id + "\n",
    )
    assert result.status == (ops.SUCCEEDED if reconcilable else ops.START_UNCERTAIN)
    assert bool(rig.local.calls) is reconcilable
    assert restarted.registry.load(op_id)["status"] == result.status


def test_start_storage_failure_before_service_has_zero_starts(rig, monkeypatch):
    def fail(_record):
        raise OSError("injected write failure")

    monkeypatch.setattr(rig.supervisor.registry, "save", fail)
    with pytest.raises(OSError, match="injected write failure"):
        rig.submit(["make", "test"], rig.root)
    assert rig.local.starts == 0


@pytest.mark.parametrize("runtime", ["claude", "codex"])
def test_prompt_replay_and_identical_text_have_distinct_wait_effects(rig, runtime):
    event_key = "prompt_id" if runtime == "claude" else "turn_id"
    shell = claude_payload if runtime == "claude" else codex_payload
    profiles = ops.load_profiles()
    profiles["github-actions-run"]["budget"]["max_requests"] = 1
    rig.remote.done_at = 10**9
    rig.supervisor = make_supervisor(
        rig.root, rig.state, rig.clock, rig.supervisor.services, profiles
    )

    def prompt(event, session):
        payload = {event_key: event, "session_id": session, "prompt": "keep waiting"}
        assert rig.verdict(payload, runtime=runtime, event=("prompt",)).returncode == 0

    def wait(session, event):
        args = ["wait", run["id"]]
        payload = {
            **shell(f"./gov op {' '.join(args)}"),
            event_key: event,
            "session_id": session,
        }
        verdict = rig.verdict(payload, runtime=runtime)
        assert verdict.returncode == 0, verdict.stderr
        scope = ops.PromptJournal(rig.state).take(args, rig.root)
        restarted = ops.Supervisor(
            rig.root,
            clock=rig.clock,
            services=rig.supervisor.services,
            state_base=rig.state,
            instruction=scope,
        )
        return restarted.wait(run["id"])

    prompt("one", "a")
    run = rig.run()
    first = wait("a", "one")
    prompt("one", "a")  # same host event
    prompt("noise", "b")  # another session
    replayed = wait("a", "one")
    assert (first.status, replayed.status) == (ops.BUDGET_EXHAUSTED,) * 2
    assert (replayed.allotment, len(rig.remote.calls)) == (1, 1)
    prompt("two", "a")  # same text, distinct host event
    renewed = wait("a", "two")
    assert (renewed.operation, renewed.allotment, len(rig.remote.calls)) == (
        run["id"],
        2,
        2,
    )
    assert (
        sum(
            row["reason"] == "user_instruction_renewed_budget"
            for row in renewed.transitions
        )
        == 1
    )


def test_prompt_in_b_keeps_a_broad_status_and_abandon_scopes(rig):
    from test_operation_supervision import gov

    rig.prompt("session-a")
    run = rig.run()
    assert rig.request(claude_payload(BROAD)).returncode == 0
    assert rig.verdict(claude_payload("./gov op list")).returncode == 0
    assert gov(rig.root, rig.state, "list").returncode == 0
    assert (
        rig.verdict(
            {"session_id": "b", "prompt_id": "session-b"}, event=("prompt",)
        ).returncode
        == 0
    )
    assert rig.request(claude_payload(REST)).returncode == 2
    for command in ("./gov op list", f"./gov op result {run['id']}"):
        assert "STATUS_QUERY" in rig.verdict(claude_payload(command)).stderr
    command = f"./gov op abandon {run['id']}"
    assert rig.verdict(claude_payload(command)).returncode == 0
    assert gov(rig.root, rig.state, "abandon", run["id"]).returncode == ops.REFUSED_EXIT
    assert rig.supervisor.registry.load(run["id"])["status"] == ops.PENDING
    # A genuine new instruction can authorize abandonment of the original handle.
    rig.prompt("eligible-abandon")
    assert rig.verdict(claude_payload(f"./gov op abandon {run['id']}")).returncode == 0
    assert gov(rig.root, rig.state, "abandon", run["id"]).returncode == 0


@pytest.fixture
def provider(rig, tmp_path, monkeypatch):
    binary = tmp_path / "bin"
    binary.mkdir()
    log = tmp_path / "provider.log"
    gh = binary / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$EFFECT_LOG"\n')
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary}:{ops.os.environ['PATH']}")
    monkeypatch.setenv("EFFECT_LOG", str(log))
    raw_start = rig.local.start

    def start(record):
        receipt = raw_start(record)
        subprocess.run(
            record["identity"]["argv"], cwd=record["identity"]["cwd"], check=True
        )
        return receipt

    monkeypatch.setattr(rig.local, "start", start)
    return log


def test_broad_scope_cross_checkout_with_separate_effect_counts(
    rig, tmp_path, provider
):
    other = tmp_path / "second-checkout"
    other.mkdir()
    run = rig.run()
    second = make_supervisor(other, rig.state, rig.clock, rig.supervisor.services)
    rig.prompt("shared")

    def submit(command):
        with pytest.raises(ops.Refused):
            second.submit(
                "local-command", {"argv": shlex.split(command), "cwd": str(other)}
            )

    # Actual downstream execution follows a permitted shell hook decision.
    candidate = rig.verdict(claude_payload(BROAD), cwd=rig.root)
    assert candidate.returncode == 0
    shell_effect(BROAD, rig.root)
    denied = rig.verdict(claude_payload(REST), cwd=other)
    assert denied.returncode == 2
    assert (
        rig.verdict(
            claude_payload(f"gh run view {RUN} -R {REPO}"), cwd=other
        ).returncode
        == 2
    )
    scope = ops.PromptJournal(rig.state).instruction(
        ops.hashlib.sha256(b"claude\0s1").hexdigest()
    )
    second = ops.Supervisor(
        other,
        clock=rig.clock,
        services=rig.supervisor.services,
        state_base=rig.state,
        instruction=scope,
    )
    submit(BROAD)
    submit(f"gh run view {RUN} -R {REPO}")
    independent = BROAD.replace(REPO, "fixture/fork")
    second.submit(
        "local-command", {"argv": shlex.split(independent), "cwd": str(other)}
    )
    assert (candidate.returncode, denied.returncode, rig.local.starts) == (0, 2, 1)
    assert len(provider.read_text().splitlines()) == 2
    assert rig.remote.calls == []
    assert "fixture/fork" in provider.read_text().splitlines()[-1]
    assert second.registry.records()[0]["id"] != run["id"]


def test_same_sha_in_distinct_repositories_and_cross_entry_dedup(rig, provider):
    rig.run()
    first = f"gh api repos/{REPO}/commits/{B}/status"
    fork = f"gh run list -R fixture/fork --commit {B}"
    assert rig.verdict(claude_payload(first)).returncode == 0
    shell_effect(first, rig.root)
    assert (
        rig.try_submit(shlex.split(f"gh run list -R {REPO} --commit {B}"), rig.root)
        is None
    )
    assert rig.try_submit(shlex.split(fork), rig.root) is not None
    assert (
        rig.verdict(
            tool(
                "mcp__codex_apps__github_get_commit_combined_status",
                repo_full_name="fixture/fork",
                commit_sha=B,
            )
        ).returncode
        == 2
    )
    assert rig.local.starts == 1
    assert len(provider.read_text().splitlines()) == 2


def test_github_alias_probes_and_reruns_keep_service_effects_at_zero(rig, provider):
    rig.run()
    config = rig.root / "gh"
    config.mkdir()
    (config / "config.yml").write_text("aliases:\n  rv: run view\n  rr: run rerun\n")
    rig.supervisor.services["local-command"] = rig.local
    scoped = [
        f"gh rv {RUN} -R {REPO}",
        f"gh rr {RUN} -R {REPO}",
        f"gh -R {REPO} rv {RUN}",
        f"gh -R fixture/fork rv {RUN}",
    ]
    # Real effects use the fixture gh executable for the admitted alias and child.
    from unittest.mock import patch

    with patch.dict(ops.os.environ, {"GH_CONFIG_DIR": str(config)}):
        outcomes = [
            rig.verdict(claude_payload(command)).returncode for command in scoped
        ]
        assert outcomes == [2, 2, 2, 0]
        shell_effect(scoped[-1], rig.root)
        assert rig.try_submit(shlex.split(scoped[0]), rig.root) is None
        assert rig.try_submit(shlex.split(scoped[1]), rig.root) is None
        assert rig.try_submit(shlex.split(scoped[-1]), rig.root) is None
        direct_control = scoped[-1].replace("fixture/fork", "fixture/distinct")
        assert rig.try_submit(shlex.split(direct_control), rig.root) is not None
    assert (rig.local.starts, len(provider.read_text().splitlines())) == (1, 2)


def test_verified_remote_result_persists_repository_run_and_sha(rig):
    requests = []

    def runner(argv, **_):
        import json

        requests.append(argv)
        return subprocess.CompletedProcess(
            argv,
            0,
            json.dumps({"status": "completed", "conclusion": "success", "headSha": A}),
            "",
        )

    rig.supervisor.services["github-actions-run"] = ops.GitHubRunService(runner)
    run = rig.run()
    result = rig.supervisor.wait(run["id"])
    restarted = make_supervisor(rig.root, rig.state, rig.clock, rig.supervisor.services)
    assert result.status == ops.SUCCEEDED
    assert (
        result.evidence
        == restarted.wait(run["id"]).evidence
        == {
            "repository": REPO,
            "run_id": RUN,
            "verified_head_sha": A,
            "conclusion": "success",
        }
    )
    assert len(requests) == 1


@pytest.mark.parametrize("repeater", ["xargs", "find"])
def test_shell_repeater_counts_invocations_at_both_entry_points(
    rig, provider, repeater
):
    rig.run()
    if repeater == "xargs":
        template = "printf '%s\\n' first second | xargs -n 1 {}"
    else:
        for name in ("marker-first", "marker-second"):
            (rig.root / name).touch()
        template = "find . -name 'marker-*' -exec {} {{}} \\;"
    remote = template.format(BROAD)
    control = template.format("printf '%s\\n'")
    verdicts, local_effects = [], []
    for command in (remote, control):
        decision = rig.verdict(claude_payload(command))
        verdicts.append(decision.returncode)
        if decision.returncode == 0:
            local_effects.extend(shell_effect(command, rig.root).splitlines())
    assert verdicts == [2, 0]
    assert len(local_effects) == 2
    assert rig.try_submit(["/bin/bash", "-c", remote], rig.root) is None
    assert rig.local.starts == 0
    assert not provider.exists()
    # The denial did not spend the allowed one-shot observation.
    assert rig.verdict(claude_payload(BROAD)).returncode == 0
    shell_effect(BROAD, rig.root)
    assert len(provider.read_text().splitlines()) == 1


def test_wildcards_and_prefix_sibling_count_actual_file_reads(rig, monkeypatch):
    for name, marker in (
        ("src/build/out.log", "PROTECTED"),
        ("src/build_info.py", "PREFIX_SIBLING"),
        ("independent/out.log", "UNRELATED"),
        ("independent/*.log", "QUOTED"),
    ):
        path = rig.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(marker + "\n")
    rig.submit(["make", "test"], rig.root, outputs=["src/build", "src/build/out.log"])
    direct_reads = []
    start = rig.local.start

    def start_and_capture(record):
        receipt = start(record)
        result = subprocess.run(
            record["identity"]["argv"],
            cwd=rig.root,
            text=True,
            capture_output=True,
            check=True,
        )
        direct_reads.extend(result.stdout.splitlines())
        return receipt

    monkeypatch.setattr(rig.local, "start", start_and_capture)
    hook_reads = []
    for command in (
        "cat src/build/*.log",
        "cat src/*/*.log",
        "cat independent/out.*",
        f"cat {shlex.quote(str(rig.root / 'src/build_info.py'))}",
        "cat 'independent/*.log'",
    ):
        result = rig.verdict(claude_payload(command))
        if result.returncode == 0:
            hook_reads.extend(shell_effect(command, rig.root).splitlines())
        rig.try_submit(["/bin/bash", "-c", command], rig.root)
    assert direct_reads == hook_reads == ["UNRELATED", "PREFIX_SIBLING", "QUOTED"]
    assert rig.local.starts == 4
    allowed = rig.verdict(tool("Read", file_path=str(rig.root / "src/build_info.py")))
    assert allowed.returncode == 0
    assert (rig.root / "src/build_info.py").read_text().strip() == "PREFIX_SIBLING"


def test_synthetic_grep_matches_separate_from_live_trace(rig):
    for name in ("src/build/report.txt", "independent/report.txt"):
        path = rig.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture marker\n")
    rig.submit(["make", "test"], rig.root, outputs=["src/build/report.txt"])
    matches = []
    for scope in ("", "src", "independent"):
        parameters = {"pattern": "fixture marker"}
        if scope:
            parameters["path"] = scope
        decision = rig.verdict(tool("Grep", **parameters))
        if decision.returncode == 0:
            matches.extend(
                path.relative_to(rig.root).as_posix()
                for path in (rig.root / scope).rglob("*.txt")
                if "fixture marker" in path.read_text()
            )
    assert matches == ["independent/report.txt"]


def test_identical_wrappers_keep_the_same_scope_until_both_dispatch(rig, provider):
    rig.run()
    rig.prompt("shared-scope")
    argv = ["submit", "--profile", "local-command", "--", *shlex.split(BROAD)]
    command = "./gov op " + shlex.join(argv)
    for _ in range(2):
        assert rig.verdict(claude_payload(command)).returncode == 0
    journal = ops.PromptJournal(rig.state)
    instructions = [journal.take(argv, rig.root), journal.take(argv, rig.root)]
    assert instructions[0] == instructions[1] and instructions[0].sequence
    for instruction in instructions:
        supervisor = ops.Supervisor(
            rig.root,
            instruction=instruction,
            services=rig.supervisor.services,
            state_base=rig.state,
            clock=rig.clock,
        )
        identity = {"argv": shlex.split(BROAD), "cwd": str(rig.root)}
        try:
            supervisor.submit("local-command", identity)
        except ops.Refused:
            pass
    assert (rig.local.starts, len(provider.read_text().splitlines())) == (1, 1)
    assert rig.verdict(claude_payload(f"true; {command}")).returncode == 2


def test_local_adapter_recovers_accepted_start_from_the_original_exit_file(rig):
    class LostReceipt(ops.LocalProcessService):
        def start(self, record):
            super().start(record)
            raise InterruptedStart

    adapter = LostReceipt()
    services = {"local-command": adapter, "local-process": adapter}
    supervisor = make_supervisor(rig.root, rig.state, rig.clock, services)
    identity = {
        "argv": ["/bin/sh", "-c", "printf 'start\\n' >> accepted.log"],
        "cwd": str(rig.root),
    }
    with pytest.raises(InterruptedStart):
        supervisor.submit("local-command", identity)
    [operation] = adapter.children
    assert adapter.children[operation].wait(timeout=10) == 0
    restarted = ops.Supervisor(rig.root, state_base=rig.state, clock=rig.clock)
    with pytest.raises(ops.Refused, match="start_uncertain"):
        restarted.submit("local-process", identity)
    result = restarted.wait(operation)
    assert (result.operation, result.status, result.requests_used) == (
        operation,
        ops.SUCCEEDED,
        1,
    )
    assert (rig.root / "accepted.log").read_text() == "start\n"
    assert "start_reconciled" in [row["reason"] for row in result.transitions]


@pytest.mark.parametrize("first_entry", ["hook", "supervisor"])
def test_run_reads_share_repository_and_instruction_scope(rig, provider, first_entry):
    rig.run()
    run = "789"
    repos = (REPO, "fixture/independent")
    for repo in repos:
        first = f"gh run view {run} -R {repo}"
        rest = f"gh api repos/{repo}/actions/runs/{run}"
        variant = first + " --json status"
        if first_entry == "hook":
            assert rig.verdict(claude_payload(first)).returncode == 0
            shell_effect(first, rig.root)
        else:
            assert rig.try_submit(shlex.split(first), rig.root) is not None
        assert rig.try_submit(shlex.split(variant), rig.root) is None
        assert rig.verdict(claude_payload(rest)).returncode == 2
        owner, name = repo.split("/")
        assert (
            rig.verdict(
                tool(
                    "mcp__github__actions_get",
                    owner=owner,
                    repo=name,
                    method="get_workflow_run",
                    resource_id=run,
                )
            ).returncode
            == 2
        )
    assert rig.local.starts == (0 if first_entry == "hook" else 2)
    assert len(provider.read_text().splitlines()) == 2


def test_run_mutation_does_not_consume_an_independent_read(rig, provider):
    rig.run()
    for command in (
        f"gh run rerun 789 -R {REPO}",
        f"gh run view 789 -R {REPO}",
    ):
        assert rig.verdict(claude_payload(command)).returncode == 0
        shell_effect(command, rig.root)
    assert len(provider.read_text().splitlines()) == 2


def test_all_find_actions_are_classified_before_dispatch(rig, provider):
    rig.run()
    for subdir in ("first", "second"):
        (rig.root / subdir).mkdir()
        (rig.root / subdir / "marker").touch()
    prefix = "find . -name marker -exec /bin/echo local-first {} \\;"
    mixed = prefix + f" -exec {BROAD} \\;"
    control = prefix + " -exec /bin/echo local-second {} \\;"
    assert rig.verdict(claude_payload(mixed)).returncode == 2
    assert rig.try_submit(["/bin/bash", "-c", mixed], rig.root) is None
    assert (rig.local.starts, provider.exists()) == (0, False)
    assert rig.verdict(claude_payload(control)).returncode == 0
    output = shell_effect(control, rig.root).splitlines()
    assert sum(line.startswith("local-first ") for line in output) == 2
    assert sum(line.startswith("local-second ") for line in output) == 2


@pytest.mark.parametrize("entry", ["hook", "supervisor"])
def test_compound_status_reads_count_per_repository(rig, provider, entry):
    rig.run()
    first = f"gh api repos/{REPO}/commits/{B}/status"
    same = f"gh run list --commit {B} -R {REPO.upper()}"
    separate = same.replace(REPO.upper(), "fixture/independent")
    repeated = f"{first}; {same}"
    distinct = f"{first}; {separate}"
    if entry == "hook":
        assert rig.verdict(claude_payload(repeated)).returncode == 2
        assert rig.verdict(claude_payload(distinct)).returncode == 0
        shell_effect(distinct, rig.root)
    else:
        assert rig.try_submit(["/bin/bash", "-c", repeated], rig.root) is None
        assert rig.try_submit(["/bin/bash", "-c", distinct], rig.root) is not None
    assert len(provider.read_text().splitlines()) == 2


def test_provider_cadence_after_interrupted_request_includes_launch_delay(rig):
    requests = []

    class DelayedProvider:
        def status(self, _record):
            if not requests:
                rig.clock.sleep(0.15)
                requests.append(rig.clock.now())
                raise InterruptedStart
            requests.append(rig.clock.now())
            return ops.Observation(ops.SUCCEEDED)

    services = {"github-actions-run": DelayedProvider()}
    profiles = ops.load_profiles()
    profiles["github-actions-run"]["completion"][ops.POLLING][
        "min_interval_seconds"
    ] = 2
    initial = make_supervisor(rig.root, rig.state, rig.clock, services, profiles)
    started = initial.submit(
        "github-actions-run", {"repository": REPO, "run_id": RUN, "head_sha": A}
    )
    with pytest.raises(InterruptedStart):
        initial.wait(started["id"])
    restarted = make_supervisor(rig.root, rig.state, rig.clock, services)
    result = restarted.wait(started["id"])
    assert result.status == ops.SUCCEEDED
    assert requests == [0.15, 2.15]
    assert result.requests_used == 2


def test_portable_archive_contains_only_declared_members(tmp_path):
    import hashlib
    import json
    import tarfile

    from tools.workspace_governance.release import archive_release

    root = tmp_path / "export"
    (root / "payload").mkdir(parents=True)
    executable = root / "payload/helper"
    executable.write_bytes(b"fixture executable\n")
    executable.chmod(0o755)
    manifest = root / "release.json"
    manifest.write_text(
        json.dumps(
            {
                "version": "test-release",
                "files": [
                    {
                        "source": "payload/helper",
                        "mode": 0o755,
                        "sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
                    }
                ],
            }
        )
    )
    archive = tmp_path / "fixture.tar.gz"
    identity = archive_release(root, archive)
    assert archive_release(root, archive) == identity
    with tarfile.open(archive) as stream:
        assert [(row.name, row.mode) for row in stream.getmembers()] == [
            ("test-release/payload/helper", 0o755),
            ("test-release/release.json", 0o644),
        ]
        assert (
            stream.extractfile("test-release/release.json").read()
            == manifest.read_bytes()
        )
    (root / "payload/._helper").touch()
    with pytest.raises(ValueError, match="undeclared"):
        archive_release(root, tmp_path / "invalid.tar.gz")
