"""Shared helpers for the tool tests."""

import asyncio

import pytest


def run_tool(tool, tool_use: dict) -> dict:
    """Invoke ``tool`` with a ``{"toolUseId", "input"}`` dict and return its result."""
    use = {
        "toolUseId": tool_use.get("toolUseId", "test"),
        "name": tool.tool_name,
        "input": tool_use.get("input", {}),
    }

    async def _run():
        result = None
        async for event in tool.stream(use, {"agent": None}):
            result = event
        return getattr(result, "tool_result", result)

    return asyncio.run(_run())


@pytest.fixture
def call_tool():
    """Return ``run_tool``, which invokes a tool as the agent event loop does."""
    return run_tool
