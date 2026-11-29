"""
Output directory file writer tool.

Wraps the Strands ``write`` tool so agents can create files inside the
configured output directory and nowhere else. A hash file is written next to
each output so incremental runs can tell what changed.

PREFERRED USAGE: Use relative paths (e.g., "./.threat-composer/components/file.json").
They are resolved against the working directory.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
from pathlib import Path

from strands import ToolContext, tool
from strands.vended_tools import make_write

from threat_composer_ai.config import get_global_config
from threat_composer_ai.tools.contained_sandbox import (
    ContainedFileSandbox,
    read_bytes,
    write_bytes,
)
from threat_composer_ai.utils import now_utc_timestamp
from threat_composer_ai.utils.relative_path_helper import resolve_relative_path


@functools.cache
def _inner():
    """The Strands write tool over the contained backend.

    Built on first use rather than at import, so that loading this module by
    path registers only the wrapper tool below.
    """
    return make_write(sandbox=ContainedFileSandbox(), name="_contained_write")


def _hash_file(file_path: str) -> str:
    """Calculate SHA256 hash of a file."""
    try:
        return hashlib.sha256(read_bytes(file_path)).hexdigest()
    except FileNotFoundError:
        return ""


def _write_hash_file_for_output(file_path: str, config) -> None:
    """Write the individual hash file for an output file."""
    try:
        hash_data = {
            "hash": f"sha256:{_hash_file(file_path)}",
            "timestamp": now_utc_timestamp(),
        }
        hashes_dir = config.output_directory / config.hashes_output_sub_dir
        hash_file_path = hashes_dir / f"{Path(file_path).name}.hash"
        write_bytes(
            str(hash_file_path), json.dumps(hash_data, indent=2).encode("utf-8")
        )
    except Exception:
        # Hash files are best effort and never fail the write.
        pass


@tool(name="threat_composer_workdir_file_write", context="tool_context")
async def threat_composer_workdir_file_write(
    path: str, content: str, tool_context: ToolContext
):
    """Write a file inside the output directory, creating or overwriting it.

    Args:
        path: Path to the file, relative to the working directory
            (e.g. './.threat-composer/<session>/components/file.json').
        content: The full file content to write.
        tool_context: Injected by the framework. Not user-facing.
    """
    if not path or not path.strip():
        raise ValueError("path parameter is required")

    absolute = path if os.path.isabs(path) else resolve_relative_path(path)
    tool_use = {
        "toolUseId": tool_context.tool_use["toolUseId"],
        "name": _inner().tool_name,
        "input": {"path": absolute, "content": content},
    }
    result = None
    async for event in _inner().stream(tool_use, {"agent": tool_context.agent}):
        result = getattr(event, "tool_result", event)

    if isinstance(result, dict) and result.get("status") != "error":
        config = get_global_config()
        if config:
            _write_hash_file_for_output(absolute, config)
    return result
