from __future__ import annotations

import logging

try:
    from .checker import SEPARATOR, build_note, resolve_binary
except ImportError:  # imported outside a package context
    # pytest walking this directory imports the file as an orphan module where
    # the relative import has no parent package. Hermes always loads the plugin
    # as a real package, so registration is only unavailable in that context.
    SEPARATOR = None
    build_note = None
    resolve_binary = None

logger = logging.getLogger(__name__)

CHECKED_TOOLS = frozenset({"write_file", "patch"})


def make_middleware(resolve=None):
    def wrap(*, tool_name, args, next_call, **_context):
        result = next_call(args)
        if tool_name not in CHECKED_TOOLS:
            return result
        try:
            probe = resolve if resolve is not None else resolve_binary
            note = build_note(tool_name, args, result, probe())
        except Exception as exc:
            logger.debug("comment-checker skipped: %s", exc)
            return result
        return result if note is None else f"{result}{SEPARATOR}{note}"

    return wrap


def register(ctx):
    ctx.register_middleware("tool_execution", make_middleware())
