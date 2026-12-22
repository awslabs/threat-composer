"""
File access for the AI tools.

Every file the tools read or write goes through ``read_bytes`` and
``write_bytes``. Reads are allowed inside the working and output directories,
writes inside the output directory only.

A path is first resolved, so a link that stays inside an allowed directory
still works and one that leaves it is refused. The resolved path is then opened
one directory at a time, relative to the allowed root, refusing any link met on
the way. Anything linked after the check is therefore refused by the operating
system instead of followed.

``ContainedFileSandbox`` exposes the same two functions to the Strands
``read`` and ``write`` tools.
"""

from __future__ import annotations

import os
import stat
from collections.abc import AsyncGenerator
from typing import Any

from strands.sandbox.base import Sandbox
from strands.sandbox.errors import SandboxPathNotFoundError
from strands.sandbox.types import ExecutionResult, FileInfo, StreamChunk

from threat_composer_ai.config import get_global_config

# The vended read tool loads a whole file before it windows the text, so the
# limit is applied here. It matches the vended tool's own media limit.
MAX_READ_BYTES = 10 * 1024 * 1024


def _too_large(path: str) -> ValueError:
    return ValueError(
        f"'{path}' is over the {MAX_READ_BYTES}-byte read limit. Read a smaller file."
    )


# Not every platform defines these flags (Windows has none of them), so each
# one is optional and defaults to 0.
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_NOFOLLOW_DIR = os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW
_WALKS = (
    os.open in os.supports_dir_fd
    and os.mkdir in os.supports_dir_fd
    and _O_NOFOLLOW != 0
    and _O_DIRECTORY != 0
)


def _roots() -> tuple[str, str]:
    """The real working and output directories."""
    config = get_global_config()
    if not config:
        raise PermissionError(
            "Global configuration not available. Cannot check file access."
        )
    return (
        os.path.realpath(config.working_directory),
        os.path.realpath(config.output_directory),
    )


def _root_of(real: str, roots: tuple[str, ...]) -> str | None:
    for root in roots:
        try:
            if os.path.commonpath([real, root]) == root:
                return root
        except ValueError:
            continue
    return None


def _denied(path: str, real: str, roots: tuple[str, ...]) -> PermissionError:
    if len(roots) == 2:
        allowed = (
            f"both the allowed working directory '{roots[0]}' and output "
            f"directory '{roots[1]}'"
        )
    else:
        allowed = f"the allowed output directory '{roots[0]}'"
    return PermissionError(
        f"Access denied: Path '{path}' resolves to '{real}' which is outside {allowed}."
    )


def resolve_for_read(path: str) -> str:
    """Resolve ``path``, following links, for the checks in ``read_bytes``."""
    return os.path.realpath(os.path.expanduser(path))


def resolve_for_write(path: str) -> str:
    """Resolve the parent of ``path``, following links, keeping the file name.

    The file itself is never followed: writing over a link is refused.
    """
    expanded = os.path.expanduser(path)
    name = os.path.basename(expanded)
    if name in ("", ".", ".."):
        raise PermissionError(f"Access denied: '{path}' does not name a file.")
    return os.path.join(os.path.realpath(os.path.dirname(expanded) or "."), name)


def _open_dir(root: str, parts: list[str], create: bool) -> int:
    """Open ``root/parts...`` one level at a time, refusing links.

    With ``create``, missing levels are made. The caller closes the result.
    """
    fd = os.open(root, os.O_RDONLY | _O_DIRECTORY)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
            next_fd = os.open(part, _NOFOLLOW_DIR, dir_fd=fd)
            os.close(fd)
            fd = next_fd
    except BaseException:
        os.close(fd)
        raise
    return fd


def _open(path: str, real: str, root: str, flags: int, create_dirs: bool) -> int:
    """Open ``real``, which lies under ``root``, without following any link."""
    parts = os.path.relpath(real, root).split(os.sep)
    if parts == ["."]:
        parts = []
    try:
        if not _WALKS:  # no dir_fd support: only the last component is protected
            if create_dirs:
                os.makedirs(os.path.dirname(real), exist_ok=True)
            return os.open(real, flags | _O_NOFOLLOW, 0o644)
        if create_dirs:
            os.makedirs(root, exist_ok=True)
        dir_fd = _open_dir(root, parts[:-1], create_dirs)
        try:
            name = parts[-1] if parts else "."
            return os.open(name, flags | _O_NOFOLLOW, 0o644, dir_fd=dir_fd)
        finally:
            os.close(dir_fd)
    except FileNotFoundError:
        raise
    except OSError as e:
        raise PermissionError(
            f"Access denied: '{path}' could not be opened safely ({e.strerror})."
        ) from e


def _read_fd(path: str, fd: int) -> bytes:
    try:
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            raise IsADirectoryError(
                f"'{path}' is a directory. Read one file at a time; use the "
                f"file listing tool to see what a directory contains."
            )
        if not stat.S_ISREG(info.st_mode):
            raise PermissionError(f"Access denied: '{path}' is not a regular file.")
        if info.st_size > MAX_READ_BYTES:
            raise _too_large(path)
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, "rb") as f:
        # Bounded, in case the file grew after the size check.
        data = f.read(MAX_READ_BYTES + 1)
    if len(data) > MAX_READ_BYTES:
        raise _too_large(path)
    return data


def read_bytes(path: str, *, output_only: bool = False) -> bytes:
    """Read a regular file inside the working or output directory.

    With ``output_only``, only the output directory is allowed.
    """
    working, output = _roots()
    roots = (output,) if output_only else (working, output)
    real = resolve_for_read(path)
    root = _root_of(real, roots)
    if root is None:
        raise _denied(path, real, roots)
    return _read_fd(
        path, _open(path, real, root, os.O_RDONLY | _O_NONBLOCK, create_dirs=False)
    )


def read_bytes_under(path: str, roots: tuple[str, ...]) -> bytes:
    """Read a regular file inside one of ``roots``.

    For callers that define their own allowed roots, such as the MCP server,
    rather than using the global configuration.
    """
    resolved_roots = tuple(os.path.realpath(root) for root in roots)
    if not resolved_roots:
        raise PermissionError(f"Access denied: no directory is allowed for '{path}'.")
    real = resolve_for_read(path)
    root = _root_of(real, resolved_roots)
    if root is None:
        raise PermissionError(
            f"Access denied: Path '{path}' resolves to '{real}' which is outside "
            f"the allowed directories: {', '.join(resolved_roots)}."
        )
    return _read_fd(
        path, _open(path, real, root, os.O_RDONLY | _O_NONBLOCK, create_dirs=False)
    )


def write_bytes(path: str, content: bytes) -> None:
    """Write a file inside the output directory, creating parent directories."""
    _, output = _roots()
    real = resolve_for_write(path)
    if _root_of(real, (output,)) is None:
        raise _denied(path, real, (output,))
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = _open(path, real, output, flags, create_dirs=True)
    with os.fdopen(fd, "wb") as f:
        f.write(content)


class ContainedFileSandbox(Sandbox):
    """The Strands sandbox over ``read_bytes`` and ``write_bytes``.

    Commands, code execution and file removal are refused.
    """

    async def execute_streaming(
        self, command: str, **kwargs: Any
    ) -> AsyncGenerator[StreamChunk | ExecutionResult, None]:
        raise PermissionError("Command execution is not available.")
        yield  # pragma: no cover

    async def execute_code_streaming(
        self, code: str, language: str, **kwargs: Any
    ) -> AsyncGenerator[StreamChunk | ExecutionResult, None]:
        raise PermissionError("Code execution is not available.")
        yield  # pragma: no cover

    async def read_file(self, path: str, **kwargs: Any) -> bytes:
        try:
            return read_bytes(path)
        except FileNotFoundError as e:
            raise SandboxPathNotFoundError(path) from e

    async def write_file(self, path: str, content: bytes, **kwargs: Any) -> None:
        write_bytes(path, content)

    async def remove_file(self, path: str, **kwargs: Any) -> None:
        raise PermissionError("Removing files is not available.")

    async def list_files(self, path: str, **kwargs: Any) -> list[FileInfo]:
        # Required by the Sandbox interface; the wrappers do not call it.
        working, output = _roots()
        real = resolve_for_read(path)
        if _root_of(real, (working, output)) is None:
            raise _denied(path, real, (working, output))
        try:
            with os.scandir(real) as entries:
                return sorted(
                    (
                        FileInfo(name=e.name, is_dir=e.is_dir(follow_symlinks=False))
                        for e in entries
                    ),
                    key=lambda info: info.name,
                )
        except (FileNotFoundError, NotADirectoryError) as e:
            raise SandboxPathNotFoundError(path) from e
