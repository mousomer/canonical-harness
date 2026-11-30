#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${HARNESS_PYTHON:-${HOME}/workspace/venvs/venv314/bin/python}"
if [[ "$#" -ne 2 || ! -x "$PYTHON" ]]; then
  echo 'Usage: replay_release.sh RELEASE_JSON EXPECTED_SHA256 (select an approved HARNESS_PYTHON)' >&2
  exit 2
fi
export PATH="$(dirname -- "$PYTHON"):/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
exec "$PYTHON" -I -B - "$ROOT" "$@" <<'PY'
import hashlib
import json
import runpy
import sys
import types
from pathlib import Path

root, manifest, expected = Path(sys.argv[1]), Path(sys.argv[2]).absolute(), sys.argv[3]
try:
    if manifest.name != "release.json" or manifest.is_symlink():
        raise ValueError("expected a regular release.json")
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("selected release manifest bytes differ")
    validate = runpy.run_path(str(root / "scripts/distribution_bootstrap.py"))["validate"]
    validate(manifest.parent, json.loads(data), expected)

    namespace = types.ModuleType("tools")
    namespace.__path__ = [
        str(manifest.parent / component / "tools")
        for component in ("payload", "distribution")
    ]
    sys.modules["tools"] = namespace
    from tools.policy_kit_distribution.verification import run_release_gate

    result = run_release_gate(manifest, expected)
except (OSError, ValueError, ImportError, KeyError, TypeError) as exc:
    print(f"Immutable replay refused ({type(exc).__name__}): {exc}", file=sys.stderr)
    raise SystemExit(2) from exc
print(json.dumps(result, sort_keys=True))
raise SystemExit(result["exit_code"])
PY
