import subprocess
import sys
from datetime import date

import pytest
from support import build_checkout, write
from tools.workspace_governance import numeric_ownership as rule

CASES = [
    (
        "py",
        "LIMIT = -1.25e2",
        "pitch = LIMIT",
        "copy = .25",
        "assert pitch == LIMIT",
        "# 42",
        "x = -2 * scale",
    ),
    (
        "gd",
        "const LIMIT := -1.25e2",
        "var pitch = LIMIT",
        "var copy = .25",
        "var expected = LIMIT",
        "# 42",
        "var x = -2 * scale",
    ),
    (
        "cpp",
        "const double LIMIT = -1.25e2;",
        "auto pitch = LIMIT;",
        "auto copy = .25;",
        "auto expected = LIMIT;",
        "// 42",
        "auto x = -2 * scale;",
    ),
]


@pytest.mark.parametrize("ext,owner,use,copy,test,comment,math", CASES)
def test_adapters(tmp_path, ext, owner, use, copy, test, comment, math):
    root = tmp_path
    (root / "src").mkdir()
    paths = [f"src/{name}.{ext}" for name in ("config", "view", "store", "test")]
    for path, line in zip(paths, [owner, use, use, test]):
        (root / path).write_text(line + "\n" + comment + "\n")
    data = {
        "owners": {
            "pitch": {
                "symbol": "LIMIT",
                "path": paths[0],
                "consumers": [
                    {"path": path, "expression": expr, "reference": "LIMIT"}
                    for path, expr in zip(paths[1:], [use, use, test])
                ],
            }
        }
    }
    write(root / rule.POLICY, data)
    assert not rule.check(root)
    (root / paths[0]).write_text(owner.replace("1.25", "2.75"))
    assert not rule.check(root)
    for path, line in zip(paths[1:], [use, use, test]):
        file = root / path
        original = file.read_text()
        file.write_text(line.replace("LIMIT", "-1.25e2") + "\n")
        assert rule.check(root)
        file.write_text(original + copy + "\n")
        assert rule.check(root)
        file.write_text(original)
    (root / paths[1]).write_text(use + "\n" + math + "\n")
    data["classes"] = [
        dict(path=paths[1], expression=math, kind="math", source="geometry")
    ]
    write(root / rule.POLICY, data)
    assert not rule.check(root)
    (root / paths[0]).write_text(owner + "\n" + owner + "\n")
    assert rule.check(root)


def test_inventory(tmp_path):
    file = tmp_path / "view.py"
    file.write_text("x = 0.4\n")
    key = rule.check(tmp_path)[0].to_dict()["fact"]
    policy = tmp_path / rule.POLICY
    write(policy, {"baseline": [dict(fingerprint=key, reviewer="owner")]})
    assert not rule.check(tmp_path)
    file.write_text("\nx = 0.4\nx = 0.4\n")
    assert rule.check(tmp_path)
    file.write_text("")
    assert rule.check(tmp_path)
    write(policy, {})
    file.write_text("x = 0.4\n")
    assert rule.check(tmp_path)
    row = dict(
        fingerprint=key,
        owner="ui",
        review_date=date.today().isoformat(),
        rationale="legacy",
        evidence="boundary",
    )
    write(policy, {"exceptions": [row]})
    assert not rule.check(tmp_path)
    row["review_date"] = "2000-01-01"
    write(policy, {"exceptions": [row]})
    assert rule.check(tmp_path)


def test_gate(tmp_path):
    root = tmp_path / "app"
    build_checkout(root)
    script = root / "src/view.py"

    def run():
        return subprocess.run(
            [
                sys.executable,
                str(root / "tools/workspace_governance/cli/gov.py"),
                "check",
                "--summary",
                "--json",
            ],
            cwd=root,
            capture_output=True,
        )

    script.write_text("opacity = .65\n")
    broken = run()
    assert broken.returncode == 1 and b"NUMERIC_OWNERSHIP" in broken.stdout
    script.write_text("from config import opacity\n")
    result = run()
    assert result.returncode == 0, (result.stdout, result.stderr)
    (root / "src/hidden.rs").write_text("const X:i32=9;")
    assert run().returncode == 1


def test_unlisted_source_and_parser_failure(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    file = tmp_path / "other" / "app.py"
    file.parent.mkdir()
    file.write_text("x = 0.6\n")
    assert rule.check(tmp_path)[0].code == "NUMERIC_OWNERSHIP"
    write(tmp_path / rule.POLICY, {"exclusions": {"other/app.py": "vendor"}})
    assert not rule.check(tmp_path)
    write(tmp_path / rule.POLICY, {})
    monkeypatch.setitem(sys.modules, "tree_sitter_python", None)
    assert rule.check(tmp_path)[0].code == "NUMERIC_COVERAGE"


def test_real_propagation(tmp_path):
    owner = tmp_path / "config.py"
    consumer = tmp_path / "view.py"
    consumer.write_text("import config\npitch = config.limit()\nprint(pitch)\n")
    write(
        tmp_path / rule.POLICY,
        {
            "owners": {
                "pitch": {
                    "symbol": "limit",
                    "path": "config.py",
                    "consumers": [
                        dict(
                            path="view.py",
                            expression="pitch = config.limit()",
                            reference="config.limit()",
                        )
                    ],
                }
            }
        },
    )
    for limit in ("0.4", "0.8"):
        owner.write_text(f"def limit():\n    return {limit}\n")
        assert not rule.check(tmp_path)
        assert (
            subprocess.check_output(
                [sys.executable, "-B", str(consumer)], cwd=tmp_path, text=True
            ).strip()
            == limit
        )
    consumer.write_text("import config\nconfig.limit()\npitch = .4\n")
    assert rule.check(tmp_path)


def test_discovery_collects_gaps_without_hiding_source(tmp_path):
    root = tmp_path / "godot"
    cache = root / ".godot"
    cache.mkdir(parents=True)
    for path in [
        root / ".DS_Store",
        root / "x.gdextension",
        cache / "filesystem_cache10",
        cache / "image.ctex",
        root / ".gitkeep",
    ]:
        path.touch()
    (root / "lib.a").write_bytes(b"!<arch>\n")
    assert rule.check(tmp_path) == []
    (cache / "logic.gd").write_text("var limit = 0.2\n")
    (root / "x.gdshader").write_text("uniform float x = ;")
    (root / "x.rs").touch()
    (root / "fake.dll").write_text("not a binary")
    issues = rule.check(tmp_path)
    assert sorted(i.code for i in issues) == ["NUMERIC_COVERAGE"] * 3 + [
        "NUMERIC_OWNERSHIP"
    ]


def test_project_settings(tmp_path):
    path = tmp_path / "project.godot"
    owner = tmp_path / "camera.gd"
    owner.write_text(
        'static func limit():\n    return ProjectSettings.get_setting("camera/limit")\n'
    )
    expr = "return Camera.limit()"
    store = tmp_path / "store.gd"
    store.write_text("func read():\n    " + expr + "\n")
    spec = dict(
        path=owner.name,
        symbol="limit",
        source=dict(path=path.name, key="camera/limit"),
        consumers=[dict(path=store.name, expression=expr, reference="Camera.limit()")],
    )
    write(tmp_path / rule.POLICY, {"owners": {"pitch": spec}})
    for value in ("1.2", "-3.5e-2"):
        path.write_text("[camera]\nlimit=" + value + "\n")
        assert not rule.check(tmp_path)
    for value in ("NaN", "true", "1\nlimit=2"):
        path.write_text("[camera]\nlimit=" + value + "\n")
        assert rule.check(tmp_path)
    path.write_text("[camera]\nlimit=1.2\n")
    owner.write_text(
        'static func limit():\n    ProjectSettings.get_setting("camera/limit")\n    return other()\n'
    )
    assert rule.check(tmp_path)


def test_registry_selector(tmp_path):
    spec = dict(
        path="ui.gd",
        symbol="minimum",
        source=dict(
            path="registry.json",
            key="/settings/@locked.opacity/min",
            receiver="spec.data",
            selector_path="controls.json",
            selector_key="/control/id",
        ),
        consumers=[
            dict(
                path="test_ui.gd",
                expression="assert(ui.minimum == expected)",
                reference="ui.minimum",
            )
        ],
    )
    write(tmp_path / rule.POLICY, {"owners": {"opacity": spec}})
    write(tmp_path / "controls.json", {"control": {"id": "locked.opacity"}})
    row = {"id": "locked.opacity", "min": 0.2, "max": 1, "default": 0.75}
    (tmp_path / "ui.gd").write_text(
        'func load_spec(spec):\n    minimum = float(spec.data.get("min"))\n'
    )
    (tmp_path / "test_ui.gd").write_text(
        "func run():\n    assert(ui.minimum == expected)\n"
    )
    for records in ([row, row], [], [dict(row, min=True)], [dict(row, min=0.9)]):
        write(tmp_path / "registry.json", {"settings": records})
        assert rule.check(tmp_path)
    write(tmp_path / "registry.json", {"settings": [row]})
    assert not rule.check(tmp_path)
    write(tmp_path / "controls.json", {"control": {"id": "other"}})
    assert rule.check(tmp_path)


@pytest.mark.parametrize(
    "name,body",
    [
        ("x.py", "a = xs[2]\nb = math.pi / 2\nsys.exit(0)\n"),
        ("x.gd", "var a = xs[2]\nvar b = PI / 2\n"),
        ("x.cpp", "auto a=xs[2]; auto b=std::numbers::pi / 2; std::exit(0);"),
    ],
)
def test_structural_roles(tmp_path, name, body):
    f = tmp_path / name
    f.write_text(body)
    assert not rule.check(tmp_path)
    f.write_text(body.replace("xs[2]", "xs[limit + 2]"))
    assert rule.check(tmp_path)[0].code == "NUMERIC_OWNERSHIP"


def test_named_contracts(tmp_path):
    for name in ("test_view.py", "view.py"):
        f = tmp_path / name
        f.write_text("EXPECTED = 0.2\n")
        row = dict(
            kind="contract",
            path=name,
            expression="EXPECTED = 0.2",
            source="display specification",
        )
        write(tmp_path / rule.POLICY, {"classes": [row]})
        assert bool(rule.check(tmp_path)) == (name == "view.py")
        row["kind"] = "protocol"
        write(tmp_path / rule.POLICY, {"classes": [row]})
        assert not rule.check(tmp_path)
        f.write_text("")


def test_protocol_cannot_exempt_arbitrary_call(tmp_path):
    expression = "set_opacity(0.2)"
    (tmp_path / "view.py").write_text(expression + "\n")
    for kind in ("protocol", "schema", "index"):
        write(
            tmp_path / rule.POLICY,
            {
                "classes": [
                    dict(
                        path="view.py",
                        expression=expression,
                        kind=kind,
                        source="review",
                    )
                ]
            },
        )
        assert rule.check(tmp_path)


def test_config_bound_gate(tmp_path):
    root = tmp_path / "app"
    build_checkout(root)
    write(root / "config/limits.json", {"limit": 0.2})
    (root / "src/view.py").write_text("value = limits.limit()\n")
    accessor = root / "src/limits.py"
    source = 'def limit():\n    return settings["limit"]\n'
    accessor.write_text(source)
    spec = dict(
        path="src/limits.py",
        symbol="limit",
        source=dict(path="config/limits.json", key="/limit", receiver="settings"),
        consumers=[
            dict(
                path="src/view.py",
                expression="value = limits.limit()",
                reference="limits.limit()",
            )
        ],
    )
    write(root / rule.POLICY, {"owners": {"view.limit": spec}})

    def gate():
        return subprocess.run(
            [
                sys.executable,
                str(root / "tools/workspace_governance/cli/gov.py"),
                "check",
                "--summary",
                "--json",
            ],
            cwd=root,
            capture_output=True,
        )

    assert gate().returncode == 0
    accessor.write_text("def limit():\n    return 0.2\n")
    result = gate()
    assert result.returncode == 1 and b"NUMERIC_COVERAGE" in result.stdout
    accessor.write_text(source)
    assert gate().returncode == 0


def test_cpp_adapters(tmp_path):
    header = tmp_path / "camera.hpp"
    header.write_text("#pragma once\nvoid f(const std::vector<int>& x = {});\n")
    unit = tmp_path / "binding.cpp"
    unit.write_text(
        'extern "C" { GDExtensionBool GDE_EXPORT start(int x) { return x; } }\n'
    )
    assert rule.check(tmp_path) == []
    unit.write_text("#define LIMIT -1.25e-2\n#define SCALE(x) ((x)*0.45)\n")
    hits = rule.check(tmp_path)
    assert [item.code for item in hits] == ["NUMERIC_OWNERSHIP"] * 2
    assert "binding.cpp:1" in hits[0].reason and "binding.cpp:2" in hits[1].reason
    for invalid in (
        "#pragma pack(4)\n",
        "#define JOIN(x) x ## 42\n",
        "void f(int a = {);\n",
        "int x = ;\n",
    ):
        unit.write_text(invalid)
        assert any(i.code == "NUMERIC_COVERAGE" for i in rule.check(tmp_path))


def test_godot_shader_inventory(tmp_path):
    from tools.workspace_governance.numeric_review import Inventory

    shader = tmp_path / "ui.gdshader"
    shader.write_text(
        "shader_type spatial;\n// 13\nuniform vec3 tint : source_color = vec3(.5);\nuniform float width : hint_range(0.0, 1.0) = 0.35;\nvoid fragment() { ALPHA = width * 2.5e-2; }\n"
    )
    report = Inventory()
    issues = rule.check(tmp_path, review=report)
    assert len(issues) == 5 and all(i.code == "NUMERIC_OWNERSHIP" for i in issues)
    assert report.roles["boundary"] == 2
    assert report.reasons["shader-range"] == 2
    assert sum("ui.gdshader:4" in i.reason for i in issues) == 3
    shader.write_text("uniform float width : hint_range(0.0, 1.0) = ;\n")
    assert rule.check(tmp_path)[0].code == "NUMERIC_COVERAGE"


def test_review_against_trusted_base(tmp_path):
    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=tmp_path,
            text=True,
        ).strip()

    git("init", "-q")
    app = tmp_path / "view.py"
    app.write_text("width = .35\n")
    key = rule.check(tmp_path)[0].fact
    row = dict(fingerprint=key, reviewer="owner")
    path = tmp_path / rule.POLICY
    write(path, {"baseline": [row]})
    git("add", ".")
    git("commit", "-qm", "reviewed inventory")
    base = git("rev-parse", "HEAD")
    assert not rule.check(tmp_path, base=base)
    app.write_text("width = .35\nwidth = .35\n")
    write(path, {"baseline": [row, row]})
    assert rule.check(tmp_path, base=base)[0].code == "NUMERIC_BASELINE"
    app.write_text("width = .35\n")
    write(path, {"baseline": [dict(row, reviewer="other")]})
    assert rule.check(tmp_path, base=base)[0].code == "NUMERIC_BASELINE"
    app.write_text("")
    write(path, {})
    assert not rule.check(tmp_path, base=base)
    app.write_text("width = .35\n")
    assert rule.check(tmp_path, base=base)[0].code == "NUMERIC_OWNERSHIP"
    assert rule.check(tmp_path, base="0" * 40)[0].code == "NUMERIC_COVERAGE"


def test_review_cli(tmp_path):
    import json

    root = tmp_path / "app"
    build_checkout(root)
    script = root / "src/view.py"
    script.write_text("width = clamp(value, .2, .8) # PRIVATE COMMENT\n")
    cmd = [
        sys.executable,
        str(root / "tools/workspace_governance/cli/gov.py"),
        "check",
        "--numeric-inventory",
        "--json",
    ]
    result = subprocess.run(cmd, cwd=root, capture_output=True)
    assert result.returncode == 1 and b"PRIVATE COMMENT" not in result.stdout
    report = json.loads(result.stdout)
    assert report["counts"]["unreviewed"] == 2
    rows = report["groups"]["NUMERIC_OWNERSHIP"]["src"]["src/view.py"]["boundary"]
    assert len(rows) == 2 and all(r["line"] == 1 for r in rows)
    script.write_text("width = config.width\n")
    assert subprocess.run(cmd, cwd=root, capture_output=True).returncode == 0
    assert (
        subprocess.run(
            cmd + ["--numeric-base", "invalid"], cwd=root, capture_output=True
        ).returncode
        == 1
    )


def test_typed_config_path(tmp_path):
    source = dict(
        path="camera.json", key="/view/bytes", receiver="Camera", getter="integer"
    )
    spec = dict(
        path="camera.gd",
        symbol="budget",
        source=source,
        consumers=[
            dict(
                path="store.gd",
                expression="return Settings.budget()",
                reference="Settings.budget()",
            )
        ],
    )
    write(tmp_path / rule.POLICY, {"owners": {"view.budget": spec}})
    (tmp_path / "store.gd").write_text("func read():\n    return Settings.budget()\n")
    file = tmp_path / "camera.gd"
    file.write_text('func budget():\n    return Camera.integer("view.bytes")\n')
    write(tmp_path / "camera.json", {"view": {"bytes": 256}})
    assert not rule.check(tmp_path)
    file.write_text('func budget():\n    return Camera.integer("other.bytes")\n')
    assert rule.check(tmp_path)
    file.write_text('func budget():\n    return Camera.integer("view.bytes")\n')
    write(tmp_path / "camera.json", {"view": {"bytes": 1.5}})
    assert rule.check(tmp_path)


@pytest.mark.parametrize(
    ("suffix", "source"),
    [
        ("py", "result = min(1.0, max(0.0, elapsed / 300.0))"),
        ("gd", "var result = clampf(elapsed / 300.0, 0.0, 1.0)"),
        ("cpp", "float result = std::clamp(elapsed / 300.0, 0.0, 1.0);"),
    ],
)
def test_review_range_operands(tmp_path, suffix, source):
    from tools.workspace_governance.numeric_review import Inventory

    path = "app." + suffix
    (tmp_path / path).write_text(source + "\n")
    report = Inventory()
    issues = rule.check(tmp_path, review=report)
    assert issues == rule.check(tmp_path)
    assert len(issues) == 3
    rows = report.groups["."][path]["boundary"]
    assert {r["literal"]: r["review"] for r in rows} == {
        "300.0": "likely-tunable",
        "1.0": "check-local",
        "0.0": "check-local",
    }
    assert report.reasons == {"unit-interval-endpoint": 2, "boundary-expression": 1}


def test_review_preserves_product_ranges(tmp_path):
    from tools.workspace_governance.numeric_review import Inventory

    (tmp_path / "view.py").write_text(
        "speed = max(1,min(10,value))\n"
        "pitch = clamp(angle, -1, 1)\n"
        "width = max(640,w)\n"
        "index = max(0, min(len(items)-1, pos))\n"
        "result = total / max(1, count)\n"
        "opacity = 0\n"
    )
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_view.py").write_text(
        "assert max(0, x) == 1\nresult = min(x * .35, .35)\n"
    )
    report = Inventory()
    issues = rule.check(tmp_path, review=report)
    assert len(issues) == 13
    assert report.priorities == {
        "check-local": 3,
        "likely-tunable": 8,
        "check-contract-or-fixture": 2,
    }
    assert report.reasons["collection-bound"] == 2
    assert report.reasons["repeated-coefficient"] == 2


def test_local_review_requires_operand_context(tmp_path):
    from tools.workspace_governance.numeric_review import Inventory

    (tmp_path / "view.py").write_text(
        "channel = min(255, color + 18)\n"
        "elapsed_seconds = elapsed_ms / 1000.0\n"
        "angle_degrees = radians * 180.0 / pi\n"
        "center = width // 2\n"
        "end = frame_count - 1\n"
        "last_index = -1\n"
        "current_scale = 1.0\n"
        "if width <= 0:\n    pass\n"
        "budget = min(255, requested) # color\n"
        "speed = 1\n"
        "duration = 1000.0\n"
    )
    report = Inventory()
    issues = rule.check(tmp_path, review=report)
    assert issues == rule.check(tmp_path)
    assert report.priorities == {"check-local": 8, "likely-tunable": 4}
    assert report.reasons["unit-conversion"] == 2
    for reason in (
        "channel-saturation",
        "geometric-half",
        "index-offset",
        "sentinel-state",
        "neutral-state",
        "comparison-guard",
    ):
        assert report.reasons[reason] == 1


def test_cross_file_ownership_candidates(tmp_path):
    from tools.workspace_governance.numeric_review import Inventory

    (tmp_path / "settings.py").write_text(
        "MIN_WINDOW_WIDTH = 640\nMAX_SPEED_LEVEL = 10\n"
        "ANIMATION_DURATION_MS_MAX = 600\n"
        "RETRY_DELAY_MS = 10\nMAX_PANEL_SIZE = 10\n"
        "a = settings.get('video.gamma', 1.5)\n"
        "local_only = 10\nlocal_only = 10\n"
    )
    (tmp_path / "input.gd").write_text("const MAX_SPEED_LEVEL := 10\n")
    (tmp_path / "render.py").write_text(
        "width = max(640.0, parsed)\n"
        "level = min(10, speed_level)\n"
        "ratio = min(1.0,max(0.0,int(duration_value)/300.0))\n"
        "RETRY_DELAY_SECONDS = 10\nMIN_PANEL_SIZE = 10\n"
        "b = config.get('video.gamma', 1.25)\n"
    )
    review = Inventory()
    issues = rule.check(tmp_path, review=review)
    assert issues == rule.check(tmp_path)
    report = review.report(issues)
    groups = report["ownership_candidates"]
    assert {(g["subject"], g["role"], g["signal"]) for g in groups} == {
        ("width", "min", "repeated-value"),
        ("speed_level", "max", "repeated-value"),
        ("key.video.gamma", "fallback", "possible-conflict"),
        ("duration", "divisor", "verify-normalization"),
    }
    by_name = {g["subject"]: g for g in groups}
    assert len(by_name["speed_level"]["sites"]) == 3
    assert by_name["duration"]["maximum_unit"] == "ms"
    assert all(s["fingerprint"] and s["line"] for g in groups for s in g["sites"])
    (tmp_path / "extra.py").write_text("OTHER_DURATION_MS_MAX = 1200\n")
    review = Inventory()
    groups = review.report(rule.check(tmp_path, review=review))["ownership_candidates"]
    assert all(g["signal"] != "verify-normalization" for g in groups)


def test_consumer_review_vocabulary_is_additive_and_isolated(tmp_path):
    from tools.workspace_governance.numeric_review import Inventory

    (tmp_path / "view.py").write_text(
        "drag_gain = .25\nwidth = 640\nx = cap_value(x, 3, 5)\n"
    )
    (tmp_path / "src/specs").mkdir(parents=True)
    (tmp_path / "src/specs/case.py").write_text("pitch = 74\n")
    before = Inventory()
    findings = rule.check(tmp_path, review=before)
    assert before.priorities == {"likely-tunable": 2, "unresolved": 3}
    policy = tmp_path / rule.POLICY
    write(
        policy,
        {
            "review_extensions": {
                "tuning_names": ["gain"],
                "fixture_directories": ["specs"],
                "clamp_calls": ["cap_value"],
            }
        },
    )
    after = Inventory()
    assert rule.check(tmp_path, review=after) == findings == rule.check(tmp_path)
    assert after.priorities == {"likely-tunable": 4, "check-contract-or-fixture": 1}
    write(policy, {})
    fresh = Inventory()
    assert rule.check(tmp_path, review=fresh) == findings
    assert fresh.groups == before.groups


@pytest.mark.parametrize(
    "extension",
    [
        {"tuning_names": [".*"]},
        {"minimum_calls": ["max"]},
        {"minimum_files": 1},
        {"fixture_directories": "specs"},
        {"units": []},
        {"regression": {}},
        None,
    ],
)
def test_review_extension_rejected_without_inventory(tmp_path, extension):
    write(tmp_path / rule.POLICY, {"review_extensions": extension})
    assert rule.check(tmp_path)[0].code == "NUMERIC_COVERAGE"


def test_pack_review_configuration(tmp_path, monkeypatch):
    import json
    from tools.workspace_governance import numeric_policy
    from tools.workspace_governance.numeric_review import Inventory

    config = json.loads(numeric_policy.DEFAULTS.read_text())
    source = tmp_path / "pack.json"
    monkeypatch.setattr(numeric_policy, "DEFAULTS", source)
    (tmp_path / "view.py").write_text("width = 22\nrate = packets / 64\n")
    config["conversions"]["64"] = "packets"
    config["confidence"]["scores"]["declaration-or-assignment"] = 0.25
    config["regression"]["local_recall"] = 0.9
    write(source, config)
    review = Inventory()
    assert len(rule.check(tmp_path, review=review)) == 2
    assert review.reasons["unit-conversion"] == 1
    assert review.policy.confidence("declaration-or-assignment") == "low"
    assert review.policy.regression_passes(local_recall=0.9, actionable_recall=1)
    assert not review.policy.regression_passes(local_recall=0.89, actionable_recall=1)
    assert not review.policy.regression_passes(local_recall=1, actionable_recall=0.99)
    for field, value in (
        ("schema_version", 2),
        ("minimum_files", True),
        ("conversions", {"100": "["}),
        ("confidence", {}),
        ("unknown", True),
    ):
        write(source, {**config, field: value})
        review = Inventory()
        issues = rule.check(tmp_path, review=review)
        assert issues[0].code == "NUMERIC_COVERAGE"
        assert review.report(issues)["status"] == "failed"
