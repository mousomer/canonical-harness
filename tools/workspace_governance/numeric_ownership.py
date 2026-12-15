"""Conservative numeric inventory. Never execute consumer code or write a baseline."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

from tools.workspace_governance import numeric_review
from tools.workspace_governance.numeric_syntax import parse, unsupported_preprocessor
from tools.workspace_governance.resolver.roles import declaration_path_defect
from tools.workspace_governance.validators.core import Diagnostic, load_manifest_json

POLICY = "config/governance/numeric_ownership.json"
LANG = {
    ".py": "python",
    ".gd": "gdscript",
    **{s: "glsl" for s in (".gdshader", ".gdshaderinc", ".glsl")},
    **{s: "cpp" for s in (".cpp", ".cc", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".inl")},
}
NUMBERS = {"integer", "float", "number_literal"}
VALUES = {
    "assignment": ("left", "right"),
    "init_declarator": ("declarator", "value"),
    "const_statement": ("name", "value"),
    "variable_statement": ("name", "value"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(row, names):
    require(
        isinstance(row, dict)
        and set(row) == set(names.split())
        and all(isinstance(v, str) and v.strip() for v in row.values()),
        f"expected nonempty fields {names}",
    )


def nodes(root):
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type != "comment":
            yield node
            stack.extend(reversed(node.named_children))


def git_sources(root):
    paths = set()
    if (root / ".git").exists():
        listing = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
            ],
            capture_output=True,
            timeout=30,
            check=True,
        )
        for raw in listing.stdout.split(b"\0"):
            name = os.fsdecode(raw)
            if name.startswith("tools/workspace_governance/"):
                continue
            if Path(name).suffix.lower() in LANG:
                paths.add(name)
    return paths


def compiled_asset(path):
    if path.name == "Info.plist" and any(
        p.endswith((".framework", ".xcframework")) for p in path.parts
    ):
        return True
    signatures = {".a": b"!<arch>\n", ".dll": b"MZ", ".so": b"\x7fELF"}
    signature = signatures.get(path.suffix)
    if signature and path.is_file():
        with path.open("rb") as stream:
            return stream.read(len(signature)) == signature
    return False


def metadata(path):
    if path.name in {".DS_Store", ".gdignore", ".gitkeep"} or path.suffix.lower() in {
        ".gdextension",
        ".gdextensionuid",
        ".pyc",
    }:
        return True
    if ".godot" in path.parts and (
        path.suffix in {".ctex", ".md5", ".bin", ".res", ".cache", ".scn"}
        or path.name == "file_cache"
        or re.fullmatch(r"filesystem_cache[0-9]+", path.name)
    ):
        return True
    # Godot macOS builds use a suffix such as .template_debug for the executable.
    if path.parent.name == path.name + ".framework" and path.is_file():
        with path.open("rb") as stream:
            return stream.read(4) in {
                bytes.fromhex(m) for m in ("cffaedfe", "cafebabe", "cafebabf")
            }
    return compiled_asset(path)


def coverage(message, path=POLICY):
    return Diagnostic(
        "NUMERIC_COVERAGE",
        "numeric_ownership",
        "project",
        (path,),
        message,
        "restore source coverage, parser and owner bindings",
    )


def parse_sources(root, paths, issues):
    for name in sorted(paths):
        path = root / name
        lang = LANG.get(path.suffix.lower())
        try:
            require(
                lang and path.is_file() and path.resolve() == path,
                f"unsupported source {name}",
            )
            yield name, parse(path, lang)
        except (
            OSError,
            ValueError,
            TypeError,
            ImportError,
            AttributeError,
            RuntimeError,
        ) as exc:
            issues.append(coverage(f"{name}: {exc}", name))


def config_path(root, name):
    require(not declaration_path_defect(name), "invalid config path")
    path = root / name
    require(
        path.is_file() and path.resolve() == path,
        f"invalid or redirected config {name}",
    )
    return path


def finite(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def registry_row(rows, identity):
    require(isinstance(rows, list) and identity, "expected registry list and id")
    row = unique(
        (r for r in rows if isinstance(r, dict) and r.get("id") == identity), identity
    )
    if {"min", "max", "default"} <= row.keys():
        require(
            all(finite(row[k]) for k in ("min", "max", "default"))
            and row["min"] <= row["default"] <= row["max"],
            f"invalid bounds for {identity}",
        )
    return row


def json_field(path, key):
    require(path.suffix == ".json" and key.startswith("/"), "expected JSON field path")
    value = load_manifest_json(path)
    for token in key[1:].split("/"):
        if token.startswith("@"):
            value = registry_row(value, token[1:])
        else:
            require(
                isinstance(value, dict) and token in value, f"missing JSON field {key}"
            )
            value = value[token]
    return value


def project_setting(path, key):
    section, sep, field = key.partition("/")
    require(section and sep and field, "missing setting section or field")
    current = None
    matches = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
        elif current == section:
            name, eq, value = line.partition("=")
            if eq and name.strip() == field:
                matches.append(value.partition(";")[0].strip())
    raw = unique(matches, key)
    require(
        re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", raw),
        f"invalid setting {key}",
    )
    return float(raw)


def config_reference(root, source):
    require(isinstance(source, dict), "invalid config source")
    path = config_path(root, source["path"])
    key = source["key"]
    if path.name == "project.godot":
        fields(source, "path key")
        value = project_setting(path, key)
        refs = {f"ProjectSettings.get_setting({json.dumps(key)})"}
    elif "getter" in source:
        fields(source, "path key receiver getter")
        require(re.fullmatch(r"(?:/[A-Za-z_]\w*)+", key), "invalid dotted getter path")
        dotted = key[1:].replace("/", ".")
        getter = source["getter"]
        require(getter in {"number", "integer", "angle"}, "unsupported typed getter")
        value = json_field(path, key)
        if getter == "integer":
            require(finite(value) and int(value) == value, "expected integral config")
        refs = {f"{source['receiver']}.{getter}({json.dumps(dotted)})"}
    else:
        if "selector_path" in source:
            fields(source, "path key receiver selector_path selector_key")
            selector = json_field(
                config_path(root, source["selector_path"]), source["selector_key"]
            )
            require(
                isinstance(selector, str) and "@" + selector in key.split("/"),
                "registry selector does not match owner",
            )
        else:
            fields(source, "path key receiver")
        value = json_field(path, key)
        receiver = source["receiver"]
        field = key.split("/")[-1]
        refs = {
            f"{receiver}.get({json.dumps(field)})",
            f"{receiver}.{field}",
            f"{receiver}[{json.dumps(field)}]",
        }
    require(finite(value), f"{key} must be finite numeric config")
    return refs


def config_site(root, files, spec):
    source = spec["source"]
    refs = config_reference(root, source)
    tree = files[spec["path"]]
    symbol = spec["symbol"]
    values = list(owner_value(tree, symbol))
    if "getter" in source or source["path"].endswith("project.godot"):
        require(len(values) == 1, f"ambiguous setting accessor {symbol}")
    matches = [
        n
        for n in values
        if n
        and text(n)
        in refs | {f"{cast}({ref})" for cast in ("float", "int") for ref in refs}
    ]
    unique(matches, f"{symbol} reading {source['key']}")
    return (source["path"], source["key"])


def structural(n):
    parent = n.parent
    if parent.type in {"subscript_arguments", "subscript_argument_list"} or (
        parent.type == "subscript" and parent.child_by_field_name("subscript") == n
    ):
        return text(n).lstrip("-").isdecimal()
    if (
        parent.type in {"binary_operator", "binary_expression"}
        and parent.child_by_field_name("right") == n
    ):
        return (
            re.fullmatch(
                r"(?:PI|math\.pi|std::numbers::pi)\s*/\s*2(?:\.0)?", text(parent)
            )
            is not None
        )
    if parent.type in {"argument_list", "arguments"} and parent.parent:
        return (
            re.fullmatch(
                r"(?:SystemExit|sys\.exit|std::exit|quit)\(\s*[01]\s*\)",
                text(parent.parent),
            )
            is not None
        )
    return False


def validate_class(row, node):
    kind = row["kind"]
    path = Path(row["path"])
    if kind in {"contract", "fixture"}:
        require(
            bool({"test", "tests", "fixtures"} & set(path.parts))
            or path.stem.startswith("test_")
            or path.stem.endswith("_test"),
            "fixture or contract outside test scope",
        )
    if kind in {"schema", "protocol"}:
        require(
            any(child.type in {*VALUES, "enumerator"} for child in nodes(node))
            and node.type
            in {*VALUES, "enumerator", "expression_statement", "declaration"},
            "expected named schema or protocol declaration",
        )
    if kind == "index":
        require(
            any(
                child.type
                in {
                    "subscript",
                    "subscript_expression",
                    "subscript_arguments",
                    "subscript_argument_list",
                }
                for child in nodes(node)
            ),
            "index requires a subscript",
        )
    require(
        node.type not in NUMBERS | {"unary_operator", "unary_expression"},
        "classify the enclosing expression",
    )


def inventory(root, data, issues):
    excluded = data.get("exclusions", {})
    require(
        isinstance(excluded, dict)
        and set(excluded.values()) <= {"vendor", "generated"},
        "invalid exclusions",
    )
    paths = git_sources(root)
    roots = data.get("roots", [])
    require(isinstance(roots, list), "invalid roots")
    for folder in set(roots) | {
        s for s in ("src", "tests", "godot", "include") if (root / s).is_dir()
    }:
        require(not declaration_path_defect(folder), "invalid source root")
        base = root / folder
        require(
            base.is_dir() and base.resolve() == base,
            f"missing or redirected root {folder}",
        )
        for directory, dirs, files in os.walk(base, onerror=raise_io):
            for name in dirs + files:
                require(
                    not (Path(directory) / name).is_symlink(),
                    f"redirected source {name}",
                )
            for name in files:
                path = Path(directory) / name
                if not metadata(path) and path.suffix.lower() not in {
                    ".md",
                    ".txt",
                    ".json",
                    ".toml",
                    ".yaml",
                    ".yml",
                    ".png",
                    ".svg",
                    ".tscn",
                    ".tres",
                    ".uid",
                    ".import",
                    ".godot",
                    ".cfg",
                    ".ini",
                    ".csv",
                    ".rst",
                }:
                    paths.add(path.relative_to(root).as_posix())
    paths.update(p.name for p in root.iterdir() if p.suffix.lower() in LANG)
    require(set(excluded) <= paths, "stale exclusion")
    yield from parse_sources(root, paths - set(excluded), issues)


def raise_io(exc):
    raise exc


def text(node):
    return node.text.decode()


def unique(matches, label):
    matches = list(matches)
    require(len(matches) == 1, f"expected exactly one binding for {label}")
    return matches[0]


def expression(files, row):
    path = row["path"]
    return unique(
        (
            n
            for n in nodes(files[path])
            if text(n) == row["expression"]
            and n.parent
            and (not n.parent.parent or text(n.parent) != text(n))
        ),
        f"{path} expected {row['expression']}",
    )


def owner_value(tree, symbol):
    for n in nodes(tree):
        if n.type in VALUES:
            left, right = VALUES[n.type]
            key = n.child_by_field_name(left)
            if key and text(key) == symbol:
                yield n.child_by_field_name(right)
        elif n.type == "function_definition":
            key = n.child_by_field_name("name") or n.child_by_field_name("declarator")
            if key and text(key) in {symbol, symbol + "()"}:
                for ret in nodes(n.child_by_field_name("body")):
                    if ret.type == "return_statement" and ret.named_children:
                        yield ret.named_children[0]


def bindings(root, data, files):
    accepted = set()
    owners = data.get("owners", {})
    require(isinstance(owners, dict), "invalid owners")
    for key, spec in owners.items():
        require(
            key.strip()
            and isinstance(spec, dict)
            and set(spec) - {"source"} == {"path", "symbol", "consumers"},
            "invalid owner",
        )
        path, symbol = spec["path"], spec["symbol"]
        fields({"path": path, "symbol": symbol}, "path symbol")
        if "source" in spec:
            site = config_site(root, files, spec)
        else:
            value = unique(owner_value(files[path], symbol), key)
            require(
                value
                and value.type in NUMBERS | {"unary_operator", "unary_expression"},
                f"{key} must own a numeric literal",
            )
            literal = unique((n for n in nodes(value) if n.type in NUMBERS), key)
            site = (path, literal.start_byte)
        require(site not in accepted, f"duplicate owner {key}")
        accepted.add(site)
        require(
            isinstance(spec["consumers"], list) and spec["consumers"],
            f"missing consumers for {key}",
        )
        for use in spec["consumers"]:
            fields(use, "path expression reference")
            try:
                node = expression(files, use)
            except (KeyError, ValueError) as exc:
                raise ValueError(
                    f"{key}: restore {symbol} in {use['path']} ({exc})"
                ) from exc
            ref = use["reference"]
            require(
                ref.removesuffix("()").replace("::", ".").split(".")[-1] == symbol
                and any(
                    text(n) == ref
                    and n.type
                    in {
                        "identifier",
                        "attribute",
                        "attribute_call",
                        "qualified_identifier",
                        "field_expression",
                        "call",
                        "call_expression",
                    }
                    and n != node
                    for n in nodes(node)
                ),
                f"{key}: restore reference to {symbol} in {use['path']}",
            )
    for row in data.get("classes", []):
        fields(row, "path expression kind source")
        require(
            row["kind"]
            in {"math", "index", "schema", "protocol", "contract", "fixture"},
            "invalid classification",
        )
        node = expression(files, row)
        validate_class(row, node)
        hits = [n for n in nodes(node) if n.type in NUMBERS]
        require(
            hits
            and node.type
            not in {
                "module",
                "source",
                "translation_unit",
                "block",
                "body",
                "compound_statement",
                "function_definition",
                "class_definition",
            },
            "invalid classification scope",
        )
        for hit in hits:
            site = (row["path"], hit.start_byte)
            require(site not in accepted, "duplicate classification")
            accepted.add(site)
    return accepted


def debt(data):
    allowed = Counter()
    for row in data.get("baseline", []):
        fields(row, "fingerprint reviewer")
        allowed[row["fingerprint"]] += 1
    for row in data.get("exceptions", []):
        fields(row, "fingerprint rationale owner review_date evidence")
        require(
            date.fromisoformat(row["review_date"]) >= datetime.now(UTC).date(),
            "expired numeric exception",
        )
        allowed[row["fingerprint"]] += 1
    return allowed


def fingerprint(path, node):
    statement = node
    while statement.parent and statement.parent.type not in {
        "module",
        "source",
        "translation_unit",
        "block",
        "body",
        "compound_statement",
        "class_body",
        "field_declaration_list",
    }:
        statement = statement.parent
    scope = []
    parent = statement.parent
    while parent:
        name = parent.child_by_field_name("name") or parent.child_by_field_name(
            "declarator"
        )
        if name:
            scope.append(text(name))
        parent = parent.parent
    identity = ["numeric-ownership-v1", path, *scope, text(statement), text(node)]
    return hashlib.sha256("\0".join(identity).encode()).hexdigest()


def policy(root):
    root = root.resolve()
    path = root / POLICY
    require(path.resolve() == path, "redirected numeric policy")
    return load_manifest_json(path) if path.exists() else {}


def scan_file(path, tree, accepted, allowed, issues, review):
    counts = review.counts if review is not None else Counter()
    for n in nodes(tree):
        if unsupported_preprocessor(n):
            issues.append(
                coverage(
                    f"unsupported preprocessor directive {path}:{n.start_point.row + 1}",
                    path,
                )
            )
        if n.type not in NUMBERS:
            continue
        if (path, n.start_byte) in accepted:
            counts["declared"] += 1
            continue
        if structural(n):
            counts["structural"] += 1
            continue
        key = fingerprint(path, n)
        if allowed[key]:
            allowed[key] -= 1
            counts["reviewed"] += 1
            continue
        counts["unreviewed"] += 1
        expr = (
            n.parent
            if n.parent.type in {"unary_operator", "unary_expression"}
            and n.parent.named_child_count == 1
            and n.parent.named_children[0] == n
            else n
        )
        literal = text(expr)
        if review is not None:
            review.add(path, n, key, literal)
        issues.append(
            Diagnostic(
                "NUMERIC_OWNERSHIP",
                key,
                "unowned",
                (path, POLICY),
                f"{path}:{n.start_point.row + 1} {literal} has no numeric owner",
                "use the authoritative accessor or review a scoped classification",
            )
        )


def check(root: Path, *, review=None, base=None):
    root = root.resolve()
    issues = []
    try:
        data = policy(root)
        require(
            set(data)
            <= {
                "roots",
                "owners",
                "classes",
                "exceptions",
                "baseline",
                "exclusions",
                "review_extensions",
            },
            "unknown numeric policy field",
        )
        for key in ("classes", "exceptions", "baseline"):
            require(isinstance(data.get(key, []), list), f"invalid {key}")
        hints = numeric_review.ReviewPolicy(data.get("review_extensions", {}))
        if review is not None:
            review.policy = hints
        files = dict(inventory(root, data, issues))
        accepted = bindings(root, data, files)
        allowed = debt(data)
        if base is not None:
            extra = numeric_review.compare(root, POLICY, data, base)
            if extra:
                issues.append(
                    Diagnostic(
                        "NUMERIC_BASELINE",
                        "growth",
                        "project",
                        (POLICY,),
                        f"{extra} new or changed review entries since {base}",
                        "obtain independent owner review before accepting new entries",
                    )
                )
        if review is not None:
            review.files = len(files)
            review.exclusions = data.get("exclusions", {})
        for path, tree in files.items():
            scan_file(path, tree, accepted, allowed, issues, review)
        if +allowed and not any(i.code == "NUMERIC_COVERAGE" for i in issues):
            issues.append(
                Diagnostic(
                    "NUMERIC_BASELINE",
                    next(iter(+allowed)),
                    "project",
                    (POLICY,),
                    "stale numeric inventory",
                    "retire repaired findings",
                )
            )
        return issues
    except (
        subprocess.SubprocessError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        ImportError,
        AttributeError,
        RuntimeError,
    ) as exc:
        return [*issues, coverage(str(exc))]
