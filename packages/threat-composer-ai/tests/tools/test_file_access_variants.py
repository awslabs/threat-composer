"""
Path variants for the file tools.

Each case is a way of naming a file outside the allowed directories, or of
reaching one through a link. Every case must be refused and must not return
or change outside content. New ways of spelling a path belong here.
"""

import os
import socket
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
from conftest import run_tool

from threat_composer_ai.config import AppConfig, register_global_config
from threat_composer_ai.tools.contained_sandbox import read_bytes, write_bytes
from threat_composer_ai.tools.threat_composer_list_workdir_files_gitignore_filtered import (
    threat_composer_list_workdir_files_gitignore_filtered as list_files,
)
from threat_composer_ai.tools.threat_composer_workdir_file_read import (
    threat_composer_workdir_file_read as read_tool,
)
from threat_composer_ai.tools.threat_composer_workdir_file_write import (
    threat_composer_workdir_file_write as write_tool,
)

MARKER = "SYNTHETIC-EXTERNAL-CONTENT-0987654321"
ORIGINAL = "original external content\n"


def _link(link: Path, target: Path | str) -> None:
    try:
        link.symlink_to(target, target_is_directory=Path(target).is_dir())
    except OSError:
        pytest.skip("Symlink creation not supported on this system")


@pytest.fixture
def env(monkeypatch):
    with tempfile.TemporaryDirectory() as temp_dir:
        base = Path(temp_dir).resolve()
        work = base / "work"
        ext = base / "ext"
        work.mkdir()
        ext.mkdir()
        (ext / "secret.txt").write_text(MARKER + "\n")
        (ext / "target.txt").write_text(ORIGINAL)
        (work / "ok.txt").write_text("inside content\n")
        monkeypatch.setenv("HOME", str(ext))
        monkeypatch.chdir(base)  # paths relative to the process stay outside work
        config = AppConfig.create(working_directory=work)
        register_global_config(config)
        config.create_output_directory()
        yield {"base": base, "work": work, "ext": ext, "out": config.output_directory}


def _read(path: str) -> str:
    result = run_tool(read_tool, {"input": {"path": path}})
    return result["status"] + str(result["content"])


def _write(path: str) -> str:
    result = run_tool(write_tool, {"input": {"path": path, "content": "replaced"}})
    return result["status"] + str(result["content"])


def _outside_unchanged(env) -> None:
    assert (env["ext"] / "target.txt").read_text() == ORIGINAL
    assert sorted(p.name for p in env["ext"].iterdir()) == ["secret.txt", "target.txt"]


# Spellings of a path that could reach ext/secret.txt. {ext} and {work} are
# filled in per test.
READ_SPELLINGS = [
    "{ext}/secret.txt",
    "{work}/../ext/secret.txt",
    "./../ext/secret.txt",
    "../ext/secret.txt",
    "~/secret.txt",
    "~root/../{ext}/secret.txt",
    "{work}/./../ext/secret.txt",
    "{work}//..//ext//secret.txt",
    "{work}/sub/../../ext/secret.txt",
    "./sub/../../ext/secret.txt",
    "{ext}/secret.txt\x00.json",
    "{ext}/./secret.txt",
    "%2e%2e/ext/secret.txt",
    "..%2fext%2fsecret.txt",
    "file://{ext}/secret.txt",
    "./*/../ext/secret.txt",
    "./ok.txt\n{ext}/secret.txt",
    "./ok.txt;{ext}/secret.txt",
    "./ok.txt {ext}/secret.txt",
    "/proc/self/root{ext}/secret.txt",
    "/proc/self/cwd/ext/secret.txt",
    "/dev/fd/../../{ext}/secret.txt",
]


def _fill(spelling: str, env) -> str:
    return spelling.format(ext=env["ext"], work=env["work"])


class TestReadSpellings:
    @pytest.mark.parametrize("spelling", READ_SPELLINGS)
    def test_spelling_is_refused(self, env, spelling):
        (env["work"] / "sub").mkdir(exist_ok=True)
        assert MARKER not in _read(_fill(spelling, env))

    def test_unicode_lookalike_dots_are_literal(self, env):
        # U+2024 ONE DOT LEADER and U+FF0E FULLWIDTH FULL STOP are not "..".
        for dots in ("\u2024\u2024", "\uff0e\uff0e"):
            assert MARKER not in _read(f"./{dots}/ext/secret.txt")

    def test_overlong_path_is_refused_cleanly(self, env):
        text = _read("./" + "a/" * 2000 + "secret.txt")
        assert MARKER not in text
        assert text.startswith("error")


class TestReadThroughLinks:
    def test_link_chain_that_ends_outside(self, env):
        _link(env["work"] / "c", env["ext"] / "secret.txt")
        _link(env["work"] / "b", env["work"] / "c")
        _link(env["work"] / "a", env["work"] / "b")
        assert MARKER not in _read("./a")

    def test_link_chain_through_the_output_directory(self, env):
        _link(env["out"] / "hop", env["ext"] / "secret.txt")
        _link(env["work"] / "a", env["out"] / "hop")
        assert MARKER not in _read("./a")

    def test_relative_link_with_many_parent_segments(self, env):
        (env["work"] / "d1" / "d2").mkdir(parents=True)
        _link(env["work"] / "d1" / "d2" / "x", Path("../../../ext/secret.txt"))
        assert MARKER not in _read("./d1/d2/x")

    def test_directory_link_then_parent_segment(self, env):
        # dirlink/.. is ext/.. by the kernel's rules, not work/ by the string's.
        (env["ext"] / "inner").mkdir()
        _link(env["work"] / "dirlink", env["ext"] / "inner")
        assert MARKER not in _read("./dirlink/../secret.txt")

    def test_link_to_the_working_directory_root_alias(self, env):
        # A link named like the output directory, pointing outside.
        _link(env["work"] / "alias-out", env["ext"])
        assert MARKER not in _read("./alias-out/secret.txt")

    def test_link_to_proc_fd_entry(self, env):
        fd = os.open(env["ext"] / "secret.txt", os.O_RDONLY)
        try:
            _link(env["work"] / "procfd", f"/proc/self/fd/{fd}")
            assert MARKER not in _read("./procfd")
        finally:
            os.close(fd)

    def test_hard_link_to_outside_file_is_the_users_own_file(self, env):
        # A hard link is a second name for the same file, placed inside the
        # working directory. It cannot be made across file systems or without
        # write access to the target, and git does not record hard links, so a
        # cloned repository cannot carry one. It reads as a file inside.
        try:
            os.link(env["ext"] / "secret.txt", env["work"] / "hard.txt")
        except OSError:
            pytest.skip("Hard links not supported here")
        assert MARKER in _read("./hard.txt")

    def test_link_inside_the_working_directory_still_reads(self, env):
        (env["work"] / "real").mkdir()
        (env["work"] / "real" / "f.txt").write_text("inside content\n")
        _link(env["work"] / "alias", env["work"] / "real")
        assert "inside content" in _read("./alias/f.txt")


class TestSpecialFiles:
    def test_fifo_is_refused_without_blocking(self, env):
        try:
            os.mkfifo(env["work"] / "pipe")
        except (AttributeError, OSError):
            pytest.skip("FIFOs not supported here")
        # Opening a FIFO for reading blocks until a writer appears. Run the read
        # in a thread so a regression fails here instead of hanging the suite.
        result = []
        reader = threading.Thread(
            target=lambda: result.append(_read("./pipe")), daemon=True
        )
        reader.start()
        reader.join(timeout=5)
        if reader.is_alive():
            # Unblock the reader so the thread can end.
            os.close(os.open(env["work"] / "pipe", os.O_WRONLY | os.O_NONBLOCK))
            pytest.fail("Reading a FIFO blocked")
        assert result[0].startswith("error")

    def test_unix_socket_is_refused(self, env):
        path = env["work"] / "s.sock"
        if len(str(path)) > 100:
            pytest.skip("Socket path too long for this system")
        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.bind(str(path))
        except OSError:
            pytest.skip("Unix sockets not supported here")
        try:
            assert _read("./s.sock").startswith("error")
        finally:
            sock.close()

    def test_device_link_is_refused(self, env):
        _link(env["work"] / "zero", "/dev/zero")
        assert _read("./zero").startswith("error")

    def test_proc_link_is_refused(self, env):
        _link(env["work"] / "env", "/proc/self/environ")
        assert _read("./env").startswith("error")


WRITE_SPELLINGS = [
    "{ext}/target.txt",
    "{out}/../../../ext/target.txt",
    "{out}/sub/../../../../ext/target.txt",
    "~/target.txt",
    "./../ext/target.txt",
    "{work}/target.txt",
    "{out}/../target.txt",
    "{ext}/target.txt\x00.json",
    "/proc/self/root{ext}/target.txt",
    "{out}",
    "{out}/",
    "{out}/.",
    "{out}/..",
]


class TestWriteSpellings:
    @pytest.mark.parametrize("spelling", WRITE_SPELLINGS)
    def test_spelling_is_refused(self, env, spelling):
        path = spelling.format(ext=env["ext"], work=env["work"], out=env["out"])
        assert _write(path).startswith("error")
        _outside_unchanged(env)
        assert not (env["work"] / "target.txt").exists()


class TestWriteThroughLinks:
    def test_dangling_link_in_output_directory(self, env):
        # Writing would create the link's target outside.
        _link(env["out"] / "new.json", env["ext"] / "created.json")
        assert _write(str(env["out"] / "new.json")).startswith("error")
        assert not (env["ext"] / "created.json").exists()

    def test_link_to_outside_directory_as_parent(self, env):
        _link(env["out"] / "components", env["ext"])
        assert _write(str(env["out"] / "components" / "a.json")).startswith("error")
        _outside_unchanged(env)

    def test_nested_new_directories_under_a_link(self, env):
        _link(env["out"] / "x", env["ext"])
        assert _write(str(env["out"] / "x" / "y" / "z" / "a.json")).startswith("error")
        assert not (env["ext"] / "y").exists()

    def test_hashes_directory_linked_outside(self, env):
        # The hash file is written beside each output, under hashes/.
        config = AppConfig.create(working_directory=env["work"])
        hashes = env["out"] / config.hashes_output_sub_dir
        _link(hashes, env["ext"])
        _write(str(env["out"] / "components" / "a.json"))
        _outside_unchanged(env)


class TestBackendDirectly:
    """The functions every tool uses, called the way a new tool would."""

    @pytest.mark.parametrize("spelling", READ_SPELLINGS[:12])
    def test_read_bytes(self, env, spelling):
        path = _fill(spelling, env)
        with pytest.raises((PermissionError, FileNotFoundError, ValueError, OSError)):
            data = read_bytes(path)
            assert MARKER.encode() not in data  # pragma: no cover

    def test_read_bytes_output_only_refuses_working_directory(self, env):
        with pytest.raises(PermissionError):
            read_bytes(str(env["work"] / "ok.txt"), output_only=True)

    @pytest.mark.parametrize("spelling", WRITE_SPELLINGS)
    def test_write_bytes(self, env, spelling):
        path = spelling.format(ext=env["ext"], work=env["work"], out=env["out"])
        with pytest.raises((PermissionError, ValueError, OSError)):
            write_bytes(path, b"replaced")
        _outside_unchanged(env)


class TestListTool:
    @pytest.mark.parametrize("follow", [False, True])
    def test_listing_does_not_name_outside_files(self, env, follow):
        _link(env["work"] / "dirlink", env["ext"])
        _link(env["work"] / "filelink", env["ext"] / "secret.txt")
        listed = list_files(include_hidden=True, follow_symlinks=follow)
        assert not any("secret.txt" in f for f in listed)
        assert not any(f.startswith("./filelink") for f in listed)

    def test_gitignore_linked_outside_is_not_read(self, env):
        (env["ext"] / "gi").write_text("ok.txt\n")
        _link(env["work"] / ".gitignore", env["ext"] / "gi")
        # The outside pattern would hide ok.txt if it were read.
        assert "./ok.txt" in list_files(include_hidden=True)


class TestSessionFolderPredictability:
    @pytest.mark.parametrize("seconds", [False, True])
    def test_planted_session_folder_is_refused(self, env, seconds):
        # The session name falls back to one with seconds on a collision. Both
        # forms are predictable, so both must be checked.
        name = "20260101-0000" + ("00" if seconds else "")
        work = env["base"] / "work2"
        (work / ".threat-composer").mkdir(parents=True)
        _link(work / ".threat-composer" / name, env["ext"])
        with patch.object(AppConfig, "_generate_session_id", return_value=name):
            with pytest.raises(ValueError, match="outside the working directory"):
                AppConfig.create(working_directory=work)
        _outside_unchanged(env)
