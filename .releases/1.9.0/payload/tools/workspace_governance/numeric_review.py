"""Read-only inventory and comparison against a reviewer-selected commit."""

from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from pathlib import Path

from tools.workspace_governance.numeric_policy import ReviewPolicy


def approved_rows(data):
    return Counter(
        (kind, json.dumps(row, sort_keys=True))
        for kind in ("baseline", "exceptions")
        for row in data.get(kind, [])
    )


def compare(root, policy_path, data, commit):
    if not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", commit):
        raise ValueError("numeric base must be a full trusted Git commit ID")

    def git(*args):
        return subprocess.run(
            ["git", "--no-replace-objects", "-C", str(root), *args],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout

    if git("cat-file", "-t", commit).strip() != b"commit":
        raise ValueError("numeric base must identify a commit")
    previous = {}
    if git("ls-tree", commit, "--", policy_path):
        previous = json.loads(git("show", f"{commit}:{policy_path}"))
    return (approved_rows(data) - approved_rows(previous)).total()


_CALLS = {"call", "call_expression", "attribute_call"}
_ZERO = {b"0", b"0.0", b"0.0f"}
_ONE = {b"1", b"1.0", b"1.0f"}


def call_name(call):
    if call is None or call.type not in _CALLS:
        return ""
    return call.named_children[0].text.decode().split(".")[-1].removeprefix("std::")


def arguments(call):
    args = call.child_by_field_name("arguments")
    return [n for n in args.named_children if not n.is_extra] if args else []


def opposing_call(policy, call, other):
    opposite = (
        policy.words["minimum_calls"]
        if call_name(call) in policy.words["maximum_calls"]
        else policy.words["maximum_calls"]
    )
    if call_name(other) in opposite:
        return other
    outer = call.parent.parent if call.parent else None
    if call_name(outer) in opposite and call in arguments(outer):
        return outer
    return None


def collection_end(expr):
    if expr.type not in {"binary_operator", "binary_expression"}:
        return False
    left, op, right = (
        expr.child_by_field_name("left"),
        expr.child_by_field_name("operator"),
        expr.child_by_field_name("right"),
    )
    return (
        call_name(left) == "len"
        and op is not None
        and op.text == b"-"
        and right is not None
        and right.text == b"1"
    )


def paired_reason(policy, node, call, pair):
    lower = call_name(call) in policy.words["maximum_calls"]
    target, opposite = (_ZERO, _ONE) if lower else (_ONE, _ZERO)
    bounds = arguments(pair)
    if node.text not in target or len(bounds) != 2:
        return None
    if any(b.text in opposite for b in bounds):
        return "unit-interval-endpoint"
    if lower and any(collection_end(b) for b in bounds):
        return "collection-bound"
    return None


def local_reason(policy, node, call):
    name = call_name(call)
    args = arguments(call)
    if name in policy.words["clamp_calls"]:
        if (
            len(args) == 3
            and node in args[1:]
            and args[1].text in _ZERO
            and args[2].text in _ONE
        ):
            return "unit-interval-endpoint"
        return None
    if (
        name in policy.words["minimum_calls"]
        and collection_end(node.parent)
        and node.parent in args
    ):
        return "collection-bound"
    if len(args) != 2 or node not in args:
        return None
    other = args[1] if args[0] == node else args[0]
    pair = opposing_call(policy, call, other)
    if pair:
        return paired_reason(policy, node, call, pair)
    elif name in policy.words["maximum_calls"] and node.text in _ZERO | _ONE:
        return "lower-bound-guard"
    return None


def boundary_hint(policy, node, call):
    if call_name(call) in policy.words["contract_calls"]:
        return "check-contract-or-fixture", "shader-range"
    reason = local_reason(policy, node, call)
    if reason:
        return "check-local", reason
    reason = "range-bound" if node in arguments(call) else "boundary-expression"
    return "likely-tunable", reason


def repeated_coefficient(node, call):
    # A test may duplicate a production formula, e.g. min(x * .3, .3).
    args = arguments(call)
    return any(a.text == node.text for a in args) and any(
        a.type in {"binary_operator", "binary_expression"}
        and any(token.type == "*" for token in a.children)
        and any(
            child.type == node.type and child.text == node.text
            for child in a.named_children
        )
        for a in args
    )


def identifier_text(expr):
    return " ".join(identifiers(expr)).encode()


def has_operator(expr, *operators):
    return any(child.type in operators for child in expr.children)


def context(node):
    current = node.parent
    while current.parent and current.type not in {
        "assignment",
        "variable_statement",
        "const_statement",
        "init_declarator",
        "return_statement",
        "expression_statement",
        "keyword_argument",
        "pair",
        "comparison_operator",
        "function_definition",
        "block",
        "source",
        "module",
    }:
        current = current.parent
    return current


def conversion_hint(policy, node, expr):
    if not has_operator(node.parent, "/", "*", "//"):
        return None
    marker = policy.conversions.get(node.text.removesuffix(b".0"))
    if marker and re.search(marker, identifier_text(expr)):
        return "unit-conversion"
    return None


def saturation_hint(policy, node, call):
    args = arguments(call)
    name = call_name(call)
    if node not in args or name in policy.words["clamp_calls"]:
        return None
    if name in policy.words["minimum_calls"] and node.text in policy.saturation:
        pattern, reason = policy.saturation[node.text]
        if pattern.search(identifier_text(call)):
            return reason
    if (
        name in policy.words["minimum_calls"]
        and node.text in _ONE
        and any(has_operator(a, "/", "*") for a in args)
    ):
        return "normalized-ceiling"
    return None


def dynamic_floor(policy, node, call):
    args = arguments(call)
    name = call_name(call)
    if name in policy.words["clamp_calls"] and len(args) == 3 and node == args[1]:
        return node.text in _ZERO and has_operator(args[2], "-")
    if name not in policy.words["maximum_calls"] or len(args) != 2 or node not in args:
        return False
    other = args[1] if args[0] == node else args[0]
    pair = opposing_call(policy, call, other)
    if not pair:
        return False
    limits = [a for a in arguments(pair) if a != call]
    for limit in limits:
        if node.text in _ZERO and limit.text in policy.saturation:
            return saturation_hint(policy, limit, pair) is not None
    return bool(limits) and all(not re.match(rb"[-+.]?\d", a.text) for a in limits)


def arithmetic_hint(policy, node, expr):
    parent = node.parent
    if (
        node.text in {b"2", b"2.0"}
        and has_operator(parent, "/", "//")
        and parent.named_children[-1] == node
        and re.search(
            policy.patterns["geometry"],
            identifier_text(expr),
        )
    ):
        return "geometric-half"
    if node.text not in _ZERO | _ONE:
        return None
    if has_operator(parent, "<", "<=", ">", ">=", "==", "!="):
        return "comparison-guard"
    if has_operator(parent, "-", "+", "+=", "-=") and parent.type not in {
        "unary_operator",
        "unary_expression",
    }:
        if node.text in _ONE and re.search(
            policy.patterns["offset"],
            identifier_text(parent),
        ):
            return "index-offset"
        if (
            parent.named_children[0] == node
            and has_operator(parent, "-")
            and node.text in _ONE
        ):
            return "unit-complement"
    if parent.type in {
        "conditional_expression",
        "ternary_expression",
        "boolean_operator",
    }:
        return "neutral-branch"
    return None


def state_hint(policy, node, expr, literal):
    if expr.type not in {"assignment", "variable_statement", "init_declarator"}:
        return None
    value = expr.child_by_field_name("right") or expr.child_by_field_name("value")
    name = (
        expr.child_by_field_name("left")
        or expr.child_by_field_name("name")
        or expr.child_by_field_name("declarator")
    )
    if not value or not name or value.text.decode() != literal:
        return None
    if name.text.isupper() or re.search(
        policy.patterns["protected_state"],
        name.text,
    ):
        return None
    if literal in policy.sentinels:
        return "sentinel-state"
    if node.text in _ZERO or (
        node.text in _ONE and re.search(policy.patterns["neutral_state"], name.text)
    ):
        return "neutral-state"
    return None


def extra_hint(policy, node, call, literal):
    expr = context(node)
    if call and node in arguments(call):
        if node.text in _ZERO | _ONE and dynamic_floor(policy, node, call):
            return "dynamic-floor"
        return saturation_hint(policy, node, call)
    return (
        conversion_hint(policy, node, expr)
        or arithmetic_hint(policy, node, expr)
        or state_hint(policy, node, expr, literal)
    )


def review_hint(policy, path, node, category, call, literal):
    if call is not None and repeated_coefficient(node, call):
        return "likely-tunable", "repeated-coefficient"
    if (
        policy.words["fixture_directories"] & set(Path(path).parts)
        or category == "assertion"
    ):
        return "check-contract-or-fixture", "test-or-assertion"
    if call is not None:
        priority, reason = boundary_hint(policy, node, call)
        if priority != "likely-tunable":
            return priority, reason
    else:
        priority, reason = "unresolved", "no-specific-hint"
    hint = extra_hint(policy, node, call, literal)
    if hint:
        return "check-local", hint
    if call:
        return priority, reason
    if tuning_name(policy, node):
        return "likely-tunable", "tuning-name"
    return "unresolved", "no-specific-hint"


def tuning_name(policy, node):
    current = node.parent
    while current:
        if current.type in {
            "assignment",
            "variable_statement",
            "const_statement",
            "init_declarator",
            "function_definition",
        }:
            name = (
                current.child_by_field_name("name")
                or current.child_by_field_name("declarator")
                or current.child_by_field_name("left")
            )
            if name and policy.tuning.search(name.text):
                return True
            break
        current = current.parent
    return False


def role(policy, path, node):
    current = node.parent
    while current:
        if call_name(current) in policy.boundaries:
            return "boundary", current
        if current.type in {"assert_statement", "static_assert_declaration"}:
            return "assertion", None
        if current.type in {
            "const_statement",
            "init_declarator",
            "assignment",
            "variable_statement",
            "enumerator",
        }:
            return "declaration-or-assignment", None
        if current.type == "return_statement":
            return "return", None
        current = current.parent
    if policy.words["fixture_directories"] & set(Path(path).parts):
        return "test-expression", None
    if path.endswith((".gdshader", ".gdshaderinc", ".glsl")):
        return "shader-expression", None
    return "expression", None


def subsystem(path):
    parts = Path(path).parts[:-1]
    for marker in ("scripts", "src", "include", "tests", "assets"):
        if marker in parts:
            i = parts.index(marker)
            return "/".join(parts[: i + 2])
    return "/".join(parts[:2]) or "."


# Candidate keys describe the role of this operand, not every number in a statement.
def bound_role(policy, call, node):
    args = arguments(call)
    name = call_name(call)
    if name in policy.words["clamp_calls"] and len(args) == 3:
        return {args[1]: "min", args[2]: "max"}.get(node)
    if (
        name in policy.words["minimum_calls"] | policy.words["maximum_calls"]
        and len(args) == 2
        and node in args
    ):
        return "min" if name in policy.words["maximum_calls"] else "max"
    return None


def target_name(expr):
    target = (
        expr.child_by_field_name("name")
        or expr.child_by_field_name("left")
        or expr.child_by_field_name("declarator")
    )
    if target and target.type in {
        "identifier",
        "name",
        "field_identifier",
        "attribute",
        "attribute_call",
        "field_expression",
    }:
        return target.text.decode().split(".")[-1]
    return ""


def config_key(policy, node):
    parent = node.parent
    if parent.type not in {"arguments", "argument_list"}:
        return ""
    call = parent.parent
    args = arguments(call)
    if (
        call_name(call) not in policy.words["getters"]
        or len(args) != 2
        or args[1] != node
    ):
        return ""
    key = args[0].text.decode()
    if re.fullmatch(r"""["'][A-Za-z_][\w./-]*["']""", key):
        value = key[1:-1]
        if call_name(call) != "get" or len(tokens(value)) > 1:
            return value
    return ""


def identifiers(expr):
    stack = [expr]
    while stack:
        item = stack.pop()
        if item.type in {"identifier", "name", "field_identifier"}:
            yield item.text.decode()
        elif item.type not in {"string", "string_literal", "comment"}:
            stack.extend(reversed(item.named_children))


def tokens(name):
    return re.findall(
        "[a-z]+|[0-9]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", name).lower()
    )


def semantic_key(policy, name, role):
    words = tokens(name)
    units = policy.words["units"]
    unit = next((w for w in reversed(words) if w in units), "")
    ignored = units | policy.words["ignored_words"]
    parts = [w for w in words if w not in ignored]
    if not parts:
        return None
    subject = "_".join(parts)
    alias = policy.aliases.get(subject)
    if alias and (alias not in policy.bound_only or role in {"min", "max"}):
        return alias, unit, role
    if subject in policy.words["normalization_names"]:
        return subject, unit, role
    if len(parts) < 2 or parts[-1] in policy.words["excluded_suffixes"]:
        return None
    return "_".join(parts), unit, role


def declared_role(policy, name):
    words = set(tokens(name))
    if words & policy.words["lower_words"]:
        return "min"
    if words & policy.words["upper_words"]:
        return "max"
    return "default"


def normalized_divisor(policy, node, call):
    parent = node.parent
    if not has_operator(parent, "/") or parent.named_children[-1] != node:
        return None
    args = arguments(call)
    if (
        len(args) != 2
        or parent not in args
        or call_name(call) not in policy.words["maximum_calls"]
    ):
        return None
    pair = opposing_call(policy, call, parent)
    if (
        not pair
        or not any(a.text in _ZERO for a in args)
        or not any(a.text in _ONE for a in arguments(pair))
    ):
        return None
    names = [
        n
        for n in identifiers(parent.named_children[0])
        if policy.words["normalization_names"].intersection(tokens(n))
    ]
    if len(names) == 1:
        return semantic_key(policy, names[0].removesuffix("_value"), "divisor")
    return None


def candidate_key(policy, node, call):
    key = config_key(policy, node)
    if key:
        return "key." + key, "", "fallback"
    expr = context(node)
    name = target_name(expr)
    role = bound_role(policy, call, node) if call else None
    if role:
        names = [name, *identifiers(call)]
        options = [semantic_key(policy, n, role) for n in names]
        return next((option for option in options if option), None)
    if call:
        return normalized_divisor(policy, node, call)
    if node.parent == expr and expr.type in {
        "assignment",
        "variable_statement",
        "init_declarator",
        "const_statement",
        "keyword_argument",
    }:
        return semantic_key(policy, name, declared_role(policy, name))
    return None


def collect_candidate(policy, groups, path, node, key, literal, call):
    identity = candidate_key(policy, node, call)
    if identity:
        groups.setdefault(identity, []).append(
            {
                "path": path,
                "line": node.start_point.row + 1,
                "fingerprint": key,
                "literal": literal,
            }
        )


def group_row(identity, sites, signal):
    subject, unit, role = identity
    return {
        "subject": subject,
        "unit": unit,
        "role": role,
        "signal": signal,
        "sites": sorted(sites, key=lambda s: (s["path"], s["line"], s["literal"])),
    }


def cross_file(policy, sites):
    return len({s["path"] for s in sites}) >= policy.minimum_files


def match_divisor(policy, identity, sites, groups):
    subject, unit, _ = identity
    matches = [
        key
        for key in groups
        if key[2] == "max"
        and (key[0] == subject or key[0].endswith("_" + subject))
        and (not unit or unit == key[1])
    ]
    if len(matches) != 1:
        return None
    maximum = matches[0]
    combined = [*sites, *groups[maximum]]
    if cross_file(policy, combined):
        result = group_row(identity, combined, "verify-normalization")
        result["maximum_subject"], result["maximum_unit"], _ = maximum
        return result
    return None


def ownership_candidates(policy, groups):
    results = []
    for identity, sites in sorted(groups.items()):
        if identity[2] == "divisor":
            match = match_divisor(policy, identity, sites, groups)
            if match:
                results.append(match)
        if not cross_file(policy, sites):
            continue
        by_value = {}
        for site in sites:
            value = re.sub(r"\.0+$", "", site["literal"])
            by_value.setdefault(value, []).append(site)
        for value in sorted(by_value):
            if cross_file(policy, by_value[value]):
                results.append(group_row(identity, by_value[value], "repeated-value"))
        if len(by_value) > 1 and ("_" in identity[0] or identity[2] == "fallback"):
            results.append(group_row(identity, sites, "possible-conflict"))
    return results


class Inventory:
    def __init__(self):
        self.policy: ReviewPolicy | None = None
        self.groups = {}
        self.counts = Counter()
        self.roles = Counter()
        self.reasons = Counter()
        self.priorities = Counter()
        self.exclusions = {}
        self.files = 0
        self.candidates = {}

    def add(self, path, node, key, literal):
        category, call = role(self.policy, path, node)
        self.roles[category] += 1
        priority, reason = review_hint(self.policy, path, node, category, call, literal)
        if priority in {"likely-tunable", "unresolved"}:
            collect_candidate(
                self.policy, self.candidates, path, node, key, literal, call
            )
        self.reasons[reason] += 1
        self.priorities[priority] += 1
        group = self.groups.setdefault(subsystem(path), {})
        rules = group.setdefault(path, {})
        rules.setdefault(category, []).append(
            {
                "line": node.start_point.row + 1,
                "literal": literal,
                "fingerprint": key,
                "syntax_confidence": self.policy.confidence(category),
                "review": priority,
                "review_reason": reason,
            }
        )

    def report(self, issues):
        return {
            "schema_version": 1,
            "status": "failed" if issues else "ok",
            "files_parsed": self.files,
            "counts": dict(self.counts),
            "roles": dict(self.roles),
            "review_reasons": dict(self.reasons),
            "priorities": dict(self.priorities),
            "ownership_candidates": ownership_candidates(self.policy, self.candidates)
            if self.policy
            else [],
            "exclusions": self.exclusions,
            "groups": {"NUMERIC_OWNERSHIP": self.groups},
            "other_diagnostics": [
                d.to_dict() for d in issues if d.code != "NUMERIC_OWNERSHIP"
            ],
        }
