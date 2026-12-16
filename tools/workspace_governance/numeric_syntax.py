"""Language adapters for numeric ownership. Never expand or execute source."""

from __future__ import annotations

import importlib
import re


def grammar(name):
    from tree_sitter import Language

    module = importlib.import_module("tree_sitter_" + name)
    return Language(module.language())


# Rewrite only single-line Godot uniform annotations. Keep hint arguments in
# their own expression on the same line so they also enter the inventory.
_HINT = re.compile(
    rb"(?m)^(?P<head>[ \t]*uniform[ \t]+\w+[ \t]+(?P<name>\w+))[ \t]*:[ \t]*"
    rb"(?P<hint>source_color|hint_range\([^()\n;]*\))"
    rb"(?P<rest>[ \t]*(?:=[^;\n]*)?;)"
)


def shader_hint(match):
    line = match["head"] + match["rest"]
    if match["hint"] != b"source_color":
        line += b" float _range_" + match["name"] + b" = " + match["hint"] + b";"
    return line


def descendants(root):
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def empty_default(node):
    # The C++ grammar inserts a missing type in a valid "= {}" parameter.
    return (
        node.is_missing
        and node.type == "type_identifier"
        and node.parent.type == "compound_literal_expression"
        and node.parent.text.strip() == b"{}"
        and node.parent.parent.type == "optional_parameter_declaration"
        and node.parent.parent.text.rstrip().endswith(b"{}")
        and re.search(rb"=\s*\{\}$", node.parent.parent.text) is not None
    )


def cpp_source(parser, source):
    tree = parser.parse(source)
    edits = []
    for node in descendants(tree.root_node):
        if (
            node.type == "ERROR"
            and node.text == b"GDE_EXPORT"
            and node.parent.type == "function_definition"
        ):
            edits.append((node.start_byte, node.end_byte, b" " * len(node.text)))
        if node.type != "preproc_arg":
            continue
        directive = node.parent
        if directive.type == "preproc_call" and re.fullmatch(
            rb"#\s*pragma\s+once\s*", directive.text
        ):
            continue
        if directive.type not in {"preproc_def", "preproc_function_def"}:
            continue
        body = node.text.strip()
        if b"#" in body or b"\\\n" in body:
            continue
        name = directive.child_by_field_name("name").text
        # The synthetic declaration keeps the macro name, expression and line.
        replacement = b"auto " + name + b" = (" + body + b");"
        parsed = parser.parse(replacement).root_node
        if not parsed.has_error and parsed.named_child_count == 1:
            edits.append((directive.start_byte, node.end_byte, replacement))
    for start, end, replacement in reversed(edits):
        source = source[:start] + replacement + source[end:]
    return source


def parse(path, lang):
    from tree_sitter import Parser

    parser = Parser(grammar(lang))
    source = path.read_bytes()
    if lang == "cpp":
        source = cpp_source(parser, source)
    if lang == "glsl":
        source = _HINT.sub(shader_hint, source)
    root = parser.parse(source).root_node
    if root.has_error:
        errors = [n for n in descendants(root) if n.is_missing or n.is_error]
        if lang != "cpp" or not errors or not all(empty_default(n) for n in errors):
            line = errors[0].start_point.row + 1 if errors else 1
            raise ValueError(f"incomplete {lang} parse in {path.name}:{line}")
    return root


def unsupported_preprocessor(node):
    if node.type != "preproc_arg":
        return False
    return not (
        node.parent.type == "preproc_call"
        and re.fullmatch(rb"#\s*pragma\s+once\s*", node.parent.text)
    )
