import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _load_plugin():
    if "hermes_plugins" not in sys.modules:
        pkg = types.ModuleType("hermes_plugins")
        pkg.__path__ = []
        sys.modules["hermes_plugins"] = pkg
    name = "hermes_plugins.comment_checker"
    spec = importlib.util.spec_from_file_location(
        name, PLUGIN_DIR / "__init__.py", submodule_search_locations=[str(PLUGIN_DIR)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


plugin = _load_plugin()
checker = sys.modules["hermes_plugins.comment_checker.checker"]
BINARY = checker.resolve_binary()
needs_binary = pytest.mark.skipif(BINARY is None, reason="comment-checker binary not installed")

WRITE_OK = json.dumps({"bytes_written": 10, "verified": True})
PATCH_OK = json.dumps({"success": True, "diff": "x"})


def _run(tool_name, args, result, resolve=checker.resolve_binary):
    calls = []

    def next_call(a):
        calls.append(a)
        return result

    out = plugin.make_middleware(resolve)(tool_name=tool_name, args=args, next_call=next_call)
    assert calls == [args]
    return out


@needs_binary
def test_write_with_what_comment_appends_note(tmp_path):
    args = {"path": str(tmp_path / "a.py"), "content": "# add one\nx = 1 + 1\n"}
    out = _run("write_file", args, WRITE_OK)
    assert out.startswith(WRITE_OK + checker.SEPARATOR)
    assert "[comment-checker]" in out
    assert "# add one" in out
    assert json.JSONDecoder().raw_decode(out)[0] == json.loads(WRITE_OK)


@needs_binary
def test_clean_write_is_unchanged(tmp_path):
    args = {"path": str(tmp_path / "a.py"), "content": "#!/usr/bin/env python\nx = 1  # noqa: E501\n"}
    assert _run("write_file", args, WRITE_OK) == WRITE_OK


@needs_binary
def test_patch_checks_new_string(tmp_path):
    base = {"path": str(tmp_path / "a.ts"), "old_string": "const a = 1"}
    assert _run("patch", dict(base, new_string="const a = 2"), PATCH_OK) == PATCH_OK
    added = dict(base, new_string="const a = 2 // set to two")
    assert "// set to two" in _run("patch", added, PATCH_OK)


@needs_binary
def test_duplicate_jsdoc_lines_are_deduped(tmp_path):
    args = {"path": str(tmp_path / "a.ts"), "content": "/** docs */\nexport function f() {}\n"}
    out = _run("write_file", args, WRITE_OK)
    assert out.count("/** docs */") == 1


@needs_binary
@pytest.mark.parametrize("result", [
    json.dumps({"error": "stale write refused"}),
    json.dumps({"success": False, "error": "no match"}),
    json.dumps({"success": True, "no_change": True}),
    "not json",
])
def test_failed_or_noop_results_are_unchanged(tmp_path, result):
    tool = "write_file" if "stale" in result else "patch"
    args = {"path": str(tmp_path / "a.py"), "content": "# c\n", "old_string": "a", "new_string": "# c\n"}
    assert _run(tool, args, result) == result


@needs_binary
def test_non_code_and_v4a_and_other_tools_are_unchanged(tmp_path):
    md = {"path": str(tmp_path / "a.md"), "content": "<!-- c -->\n"}
    assert _run("write_file", md, WRITE_OK) == WRITE_OK
    v4a = {"mode": "patch", "patch": "*** Begin Patch"}
    assert _run("patch", v4a, PATCH_OK) == PATCH_OK
    assert _run("read_file", {"path": "x.py"}, "# c") == "# c"


def test_missing_binary_fails_open(tmp_path):
    args = {"path": str(tmp_path / "a.py"), "content": "# c\nx = 1\n"}
    assert _run("write_file", args, WRITE_OK, resolve=lambda: None) == WRITE_OK


def test_checker_crash_fails_open(tmp_path):
    def boom():
        raise RuntimeError("x")

    args = {"path": str(tmp_path / "a.py"), "content": "# c\n"}
    assert _run("write_file", args, WRITE_OK, resolve=boom) == WRITE_OK


def test_sibling_footer_survives(tmp_path):
    if BINARY is None:
        pytest.skip("binary missing")
    footered = WRITE_OK + "\n\n---\n\nInstructions from: /x/AGENTS.md\nrules"
    args = {"path": str(tmp_path / "a.py"), "content": "# c\nx = 1\n"}
    out = _run("write_file", args, footered)
    assert out.startswith(footered)
    assert "[comment-checker]" in out
