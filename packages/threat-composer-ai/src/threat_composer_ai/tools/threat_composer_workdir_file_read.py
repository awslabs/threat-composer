"""
Working directory and output directory file reader tool.

Wraps the Strands ``read`` tool so agents can read files inside the configured
working directory (source code) and output directory (generated files) and
nowhere else.

PREFERRED USAGE: Use relative paths (e.g., "./components/file.json",
"./src/main.py"). They are resolved against the working directory, which keeps
prompts concise.

The tool reads one file per call and returns numbered lines. Use ``offset`` and
``limit`` to read a window of a long file. Use the file listing tool to find
files.
"""

from __future__ import annotations

import functools
import os

from strands import ToolContext, tool
from strands.vended_tools import make_read

from threat_composer_ai.tools.contained_sandbox import ContainedFileSandbox
from threat_composer_ai.utils.relative_path_helper import resolve_relative_path


@functools.cache
def _inner():
    """The Strands read tool over the contained backend.

    Built on first use rather than at import, so that loading this module by
    path registers only the wrapper tool below.
    """
    return make_read(sandbox=ContainedFileSandbox(), name="_contained_read")


@tool(name="threat_composer_workdir_file_read", context="tool_context")
async def threat_composer_workdir_file_read(
    path: str,
    tool_context: ToolContext,
    offset: int | None = None,
    limit: int | None = None,
):
    """Read one file from the working or output directory.

    Text is returned as numbered lines. Images and PDFs are returned as media.
    Use relative paths from the working directory (e.g. './src/main.py').
    Reads one file per call: no wildcards and no comma-separated lists. To find
    files, use the file listing tool.

    Args:
        path: Path to one file, relative to the working directory (e.g. './src/main.py').
        tool_context: Injected by the framework. Not user-facing.
        offset: 1-indexed line to start from. Defaults to the first line.
        limit: Maximum number of lines to return.
    """
    if not path or not path.strip():
        raise ValueError("path parameter is required")

    absolute = path if os.path.isabs(path) else resolve_relative_path(path)
    arguments: dict = {"path": absolute}
    if offset is not None:
        arguments["offset"] = offset
    if limit is not None:
        arguments["limit"] = limit

    tool_use = {
        "toolUseId": tool_context.tool_use["toolUseId"],
        "name": _inner().tool_name,
        "input": arguments,
    }
    result = None
    async for event in _inner().stream(tool_use, {"agent": tool_context.agent}):
        result = getattr(event, "tool_result", event)

    # Keep tool output short: show paths relative to the working directory.
    if isinstance(result, dict):
        content = []
        for item in result.get("content", []):
            if isinstance(item, dict) and "text" in item:
                item = {**item, "text": _relativize(item["text"])}
            content.append(item)
        result = {**result, "content": content}
    return result


def _relativize(text: str) -> str:
    from threat_composer_ai.config import get_global_config

    config = get_global_config()
    if not config:
        return text
    root = str(config.working_directory.resolve())
    return text.replace(root + os.sep, "./").replace(root, ".")
