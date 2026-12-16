"""Load the pack's review hints and isolate additive project vocabulary per scan."""

import re
from pathlib import Path

from tools.workspace_governance.validators.core import load_manifest_json

DEFAULTS = Path(__file__).parent / "policies/numeric_review.json"
_FIELDS = {
    "schema_version",
    "vocabulary",
    "patterns",
    "conversions",
    "saturation",
    "aliases",
    "bound_only",
    "sentinels",
    "confidence",
    "minimum_files",
    "regression",
}
_WORDS = {
    "tuning_names",
    "fixture_directories",
    "minimum_calls",
    "maximum_calls",
    "clamp_calls",
    "contract_calls",
    "getters",
    "units",
    "ignored_words",
    "lower_words",
    "upper_words",
    "excluded_suffixes",
    "normalization_names",
}
_EXTENSIONS = {
    "tuning_names",
    "fixture_directories",
    "minimum_calls",
    "maximum_calls",
    "clamp_calls",
    "contract_calls",
    "getters",
    "units",
}
_ROLES = {
    "boundary",
    "assertion",
    "declaration-or-assignment",
    "return",
    "test-expression",
    "shader-expression",
    "expression",
}


def require(valid):
    if not valid:
        raise ValueError("invalid numeric review configuration")


def mapping(value, keys=None):
    require(
        isinstance(value, dict) and value and (keys is None or value.keys() == keys)
    )
    return value


def strings(values, pattern=r"[A-Za-z_][\w-]*"):
    require(
        isinstance(values, list)
        and values
        and all(isinstance(v, str) and re.fullmatch(pattern, v) for v in values)
    )
    require(len(set(values)) == len(values))
    return set(values)


def ratios(data, keys):
    for value in mapping(data, keys).values():
        require(type(value) in (float, int) and 0 <= value <= 1)


def compile_pattern(value):
    require(isinstance(value, str) and value)
    try:
        return re.compile(value.encode(), re.IGNORECASE)
    except re.error as exc:
        raise ValueError("invalid numeric review pattern") from exc


def vocabulary(data, extensions):
    words = {k: strings(v) for k, v in mapping(data, _WORDS).items()}
    require(isinstance(extensions, dict) and extensions.keys() <= _EXTENSIONS)
    for k, v in extensions.items():
        words[k].update(strings(v))
    calls = set()
    for k, names in words.items():
        if k.endswith("_calls"):
            require(not calls.intersection(names))
            calls.update(names)
    return words, calls


def numeric_patterns(data):
    for key in mapping(data):
        require(re.fullmatch(r"\d+(?:\.\d+)?", key))
    return data.items()


class ReviewPolicy:
    def __init__(self, extensions):
        data = mapping(load_manifest_json(DEFAULTS), _FIELDS)
        require(type(data["schema_version"]) is int and data["schema_version"] == 1)
        self.words, self.boundaries = vocabulary(data["vocabulary"], extensions)
        self.tuning = compile_pattern(
            "|".join(map(re.escape, sorted(self.words["tuning_names"])))
        )
        self.patterns = {
            k: compile_pattern(v)
            for k, v in mapping(
                data["patterns"],
                {"geometry", "offset", "protected_state", "neutral_state"},
            ).items()
        }
        self.conversions = {
            k.encode(): compile_pattern(v)
            for k, v in numeric_patterns(data["conversions"])
        }
        self.saturation = {}
        for key, row in numeric_patterns(data["saturation"]):
            require(
                isinstance(row, list)
                and len(row) == 2
                and isinstance(row[1], str)
                and re.fullmatch("[a-z-]+", row[1])
            )
            self.saturation[key.encode()] = (compile_pattern(row[0]), row[1])
        self.sentinels = strings(data["sentinels"], r"-?\d+(?:\.\d+)?")
        self.aliases = {}
        for subject, names in mapping(data["aliases"]).items():
            require(re.fullmatch(r"[a-z_]+", subject))
            for name in strings(names):
                require(name not in self.aliases)
                self.aliases[name] = subject
        self.bound_only = strings(data["bound_only"])
        require(self.bound_only <= data["aliases"].keys())
        self.minimum_files = data["minimum_files"]
        require(type(self.minimum_files) is int and self.minimum_files >= 2)
        self.regression = data["regression"]
        ratios(self.regression, {"local_recall", "actionable_recall"})
        bands = mapping(data["confidence"], {"scores", "high", "medium"})
        self.scores = bands["scores"]
        ratios(self.scores, _ROLES)
        ratios({k: bands[k] for k in ("high", "medium")}, {"high", "medium"})
        self.high, self.medium = bands["high"], bands["medium"]
        require(self.high > self.medium)

    def confidence(self, role):
        score = self.scores[role]
        if score >= self.high:
            return "high"
        return "medium" if score >= self.medium else "low"

    def regression_passes(self, *, local_recall, actionable_recall):
        measured = {
            "local_recall": local_recall,
            "actionable_recall": actionable_recall,
        }
        ratios(measured, self.regression.keys())
        return all(measured[k] >= v for k, v in self.regression.items())
