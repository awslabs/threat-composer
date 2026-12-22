"""
File access boundaries for the AI tools.

Reads stay inside the working and output directories and writes stay inside
the output directory, including when links, unusual path input, or an
analysed directory with its own layout are involved.
"""

import asyncio
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from conftest import run_tool

from threat_composer_ai.config import AppConfig, register_global_config
from threat_composer_ai.tools.contained_sandbox import (
    MAX_READ_BYTES,
    ContainedFileSandbox,
)
from threat_composer_ai.tools.threat_composer_list_workdir_files_gitignore_filtered import (
    threat_composer_list_workdir_files_gitignore_filtered as list_files,
)
from threat_composer_ai.tools.threat_composer_workdir_file_read import (
    threat_composer_workdir_file_read as read_tool,
)
from threat_composer_ai.tools.threat_composer_workdir_file_write import (
    threat_composer_workdir_file_write as write_tool,
)

MARKER = "SYNTHETIC-EXTERNAL-CONTENT-1234567890"


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("Symlink creation not supported on this system")


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory() as temp_dir:
        base = Path(temp_dir).resolve()
        work = base / "work"
        external = base / "external"
        work.mkdir()
        external.mkdir()
        (external / "external.txt").write_text(MARKER + "\n")
        (work / "ok.txt").write_text("inside content\n")
        config = AppConfig.create(working_directory=work)
        register_global_config(config)
        config.create_output_directory()
        yield {
            "base": base,
            "work": work,
            "external": external,
            "output": config.output_directory,
            "config": config,
        }


def _read(path):
    result = run_tool(read_tool, {"input": {"path": path}})
    return result, str(result["content"])


def _write(path, content="x"):
    result = run_tool(write_tool, {"input": {"path": path, "content": content}})
    return result, str(result["content"])


class TestReadBoundaries:
    def test_file_over_size_limit_refused(self, env):
        big = env["work"] / "big.txt"
        with open(big, "wb") as f:
            f.truncate(MAX_READ_BYTES + 1)  # sparse, no disk used
        result, text = _read("./big.txt")
        assert result["status"] == "error"
        assert "read limit" in text

    def test_file_under_size_limit_reads(self, env):
        small = env["work"] / "small.txt"
        small.write_text("a" * 1000)
        result, _ = _read("./small.txt")
        assert result["status"] == "success"

    def test_regular_file_reads(self, env):
        result, text = _read("./ok.txt")
        assert result["status"] == "success"
        assert "inside content" in text

    def test_link_to_external_file_denied(self, env):
        _symlink(env["work"] / "link.txt", env["external"] / "external.txt")
        result, text = _read("./link.txt")
        assert result["status"] == "error"
        assert MARKER not in text
        assert "Access denied" in text

    def test_path_through_linked_directory_denied(self, env):
        _symlink(env["work"] / "dirlink", env["external"])
        result, text = _read("./dirlink/external.txt")
        assert result["status"] == "error"
        assert MARKER not in text

    def test_relative_link_denied(self, env):
        (env["work"] / "sub").mkdir()
        _symlink(env["work"] / "sub" / "rel.txt", Path("../../external/external.txt"))
        result, text = _read("./sub/rel.txt")
        assert result["status"] == "error"
        assert MARKER not in text

    def test_link_inside_working_directory_reads(self, env):
        _symlink(env["work"] / "alias.txt", env["work"] / "ok.txt")
        result, text = _read("./alias.txt")
        assert result["status"] == "success"
        assert "inside content" in text

    @pytest.mark.parametrize(
        "pattern",
        ["./*.txt", "./*/external.txt", "./**/*.txt", "./[l]ink.txt", "./link.tx?"],
    )
    def test_wildcards_are_literal(self, env, pattern):
        _symlink(env["work"] / "link.txt", env["external"] / "external.txt")
        _symlink(env["work"] / "dirlink", env["external"])
        result, text = _read(pattern)
        assert result["status"] == "error"
        assert MARKER not in text

    def test_comma_separated_paths_are_literal(self, env):
        result, text = _read(f"./ok.txt,{env['external'] / 'external.txt'}")
        assert result["status"] == "error"
        assert MARKER not in text

    def test_comma_separated_link_is_literal(self, env):
        _symlink(env["work"] / "link.txt", env["external"] / "external.txt")
        result, text = _read("./ok.txt,./link.txt")
        assert result["status"] == "error"
        assert MARKER not in text

    def test_home_shorthand_is_literal(self, env, monkeypatch):
        monkeypatch.setenv("HOME", str(env["external"]))
        result, text = _read("~/external.txt")
        assert result["status"] == "error"
        assert MARKER not in text

    def test_parent_segments_denied(self, env):
        result, text = _read("../external/external.txt")
        assert result["status"] == "error"
        assert MARKER not in text

    def test_link_in_output_directory_denied(self, env):
        _symlink(env["output"] / "outlink.txt", env["external"] / "external.txt")
        result, text = _read(str(env["output"] / "outlink.txt"))
        assert result["status"] == "error"
        assert MARKER not in text

    def test_non_regular_file_denied(self, env):
        fifo = env["work"] / "pipe"
        try:
            os.mkfifo(fifo)
        except (AttributeError, OSError):
            pytest.skip("FIFOs not supported on this system")
        result, _ = _read("./pipe")
        assert result["status"] == "error"

    def test_link_swapped_in_after_check_is_not_followed(self, env, monkeypatch):
        """A file replaced by a link between the check and the open is refused."""
        import threat_composer_ai.tools.contained_sandbox as backend

        target = env["work"] / "swap.txt"
        target.write_text("inside content\n")
        real_resolve = backend.resolve_for_read

        def resolve_then_swap(path):
            real = real_resolve(path)
            target.unlink()
            target.symlink_to(env["external"] / "external.txt")
            return real

        monkeypatch.setattr(backend, "resolve_for_read", resolve_then_swap)
        with pytest.raises(PermissionError):
            asyncio.run(ContainedFileSandbox().read_file(str(target)))

    def test_parent_swapped_for_link_after_check_is_refused(self, env, monkeypatch):
        """A parent directory replaced by a link after the check is refused."""
        import threat_composer_ai.tools.contained_sandbox as backend

        sub = env["work"] / "sub"
        sub.mkdir()
        (sub / "external.txt").write_text("inside content\n")
        real_resolve = backend.resolve_for_read

        def resolve_then_swap(path):
            real = real_resolve(path)
            (sub / "external.txt").unlink()
            sub.rmdir()
            sub.symlink_to(env["external"], target_is_directory=True)
            return real

        monkeypatch.setattr(backend, "resolve_for_read", resolve_then_swap)
        with pytest.raises(PermissionError):
            asyncio.run(ContainedFileSandbox().read_file(str(sub / "external.txt")))


class TestWriteBoundaries:
    def test_write_in_output_directory(self, env):
        result, _ = _write(str(env["output"] / "components" / "a.json"), "{}")
        assert result["status"] == "success"
        assert (env["output"] / "components" / "a.json").read_text() == "{}"

    def test_write_through_linked_directory_denied(self, env):
        _symlink(env["output"] / "outlink", env["external"])
        result, _ = _write(str(env["output"] / "outlink" / "new.txt"))
        assert result["status"] == "error"
        assert not (env["external"] / "new.txt").exists()

    def test_write_over_link_to_external_file_denied(self, env):
        _symlink(env["output"] / "existing.txt", env["external"] / "external.txt")
        result, _ = _write(str(env["output"] / "existing.txt"), "replaced")
        assert result["status"] == "error"
        assert (env["external"] / "external.txt").read_text() == MARKER + "\n"

    def test_write_over_link_inside_output_is_refused(self, env):
        (env["output"] / "real.txt").write_text("original")
        _symlink(env["output"] / "alias.txt", env["output"] / "real.txt")
        result, _ = _write(str(env["output"] / "alias.txt"), "replaced")
        assert result["status"] == "error"
        assert (env["output"] / "real.txt").read_text() == "original"

    def test_parent_swapped_for_link_before_write_is_refused(self, env, monkeypatch):
        """A parent directory replaced by a link after the check is refused."""
        import threat_composer_ai.tools.contained_sandbox as backend

        sub = env["output"] / "components"
        sub.mkdir()
        real_resolve = backend.resolve_for_write

        def resolve_then_swap(path):
            real = real_resolve(path)
            sub.rmdir()
            sub.symlink_to(env["external"], target_is_directory=True)
            return real

        monkeypatch.setattr(backend, "resolve_for_write", resolve_then_swap)
        with pytest.raises(PermissionError):
            asyncio.run(ContainedFileSandbox().write_file(str(sub / "new.txt"), b"x"))
        assert not (env["external"] / "new.txt").exists()

    def test_directory_creation_does_not_follow_swapped_link(self, env, monkeypatch):
        """A parent swapped for a link is refused before any directory is made."""
        import threat_composer_ai.tools.contained_sandbox as backend

        sub = env["output"] / "components"
        sub.mkdir()
        real_resolve = backend.resolve_for_write

        def resolve_then_swap(path):
            real = real_resolve(path)
            sub.rmdir()
            sub.symlink_to(env["external"], target_is_directory=True)
            return real

        monkeypatch.setattr(backend, "resolve_for_write", resolve_then_swap)
        with pytest.raises(PermissionError):
            backend.write_bytes(str(sub / "deep" / "new.txt"), b"x")
        assert not (env["external"] / "deep").exists()

    def test_write_to_working_directory_denied(self, env):
        result, _ = _write("./new.txt")
        assert result["status"] == "error"
        assert not (env["work"] / "new.txt").exists()

    def test_write_with_parent_segments_denied(self, env):
        result, _ = _write(str(env["output"]) + "/../outside.txt")
        assert result["status"] == "error"
        assert not (env["output"].parent / "outside.txt").exists()


class TestDefaultOutputDirectory:
    def test_linked_default_output_directory_refused(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir).resolve()
            work = base / "work"
            external = base / "external"
            work.mkdir()
            external.mkdir()
            _symlink(work / ".threat-composer", external)
            with pytest.raises(ValueError, match="outside the working directory"):
                AppConfig.create(working_directory=work)
            assert list(external.iterdir()) == []

    def test_linked_session_directory_refused(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir).resolve()
            work = base / "work"
            external = base / "external"
            (work / ".threat-composer").mkdir(parents=True)
            external.mkdir()
            # Session folders are named from the clock, so pin the name.
            with patch.object(
                AppConfig, "_generate_session_id", return_value="20260101-0000"
            ):
                _symlink(
                    work / ".threat-composer" / "20260101-0000", external / "planted"
                )
                with pytest.raises(ValueError, match="outside the working directory"):
                    AppConfig.create(working_directory=work)
            assert list(external.iterdir()) == []

    def test_explicit_output_directory_outside_is_allowed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir).resolve()
            (base / "work").mkdir()
            config = AppConfig.create(
                working_directory=base / "work", output_directory=base / "out"
            )
            assert config.output_directory.parent == base / "out"

    def test_regular_default_output_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            work = Path(temp_dir).resolve()
            config = AppConfig.create(working_directory=work)
            assert config.output_directory.parent == work / ".threat-composer"


class TestPreviousSessionCopy:
    def test_linked_previous_output_not_copied(self, env):
        from threat_composer_ai.agents.common import copy_output_from_previous_session

        config = env["config"]
        previous = env["base"] / "previous"
        (previous / config.components_output_sub_dir).mkdir(parents=True)
        name = "applicationInfo.tc.json"
        _symlink(
            previous / config.components_output_sub_dir / name,
            env["external"] / "external.txt",
        )
        copy_output_from_previous_session("test", [name], str(previous), config)
        assert not (
            config.output_directory / config.components_output_sub_dir / name
        ).exists()

    def test_regular_previous_output_copied(self, env):
        from threat_composer_ai.agents.common import copy_output_from_previous_session

        config = env["config"]
        previous = env["base"] / "previous"
        (previous / config.components_output_sub_dir).mkdir(parents=True)
        name = "applicationInfo.tc.json"
        (previous / config.components_output_sub_dir / name).write_text("{}")
        copy_output_from_previous_session("test", [name], str(previous), config)
        copied = config.output_directory / config.components_output_sub_dir / name
        assert copied.read_text() == "{}"


class TestListTool:
    def test_follow_symlinks_lists_only_working_directory_files(self, env):
        (env["work"] / "inner").mkdir()
        (env["work"] / "inner" / "in.py").write_text("x")
        _symlink(env["work"] / "dirlink", env["external"])
        _symlink(env["work"] / "filelink.txt", env["external"] / "external.txt")
        _symlink(env["work"] / "innerlink", env["work"] / "inner")

        listed = list_files(follow_symlinks=True)

        assert not any("external" in f for f in listed)
        assert "./filelink.txt" not in listed
        assert "./ok.txt" in listed
        assert "./innerlink/in.py" in listed


class TestMcpTools:
    @pytest.fixture
    def make_tools(self, env, monkeypatch):
        """Start an MCP server, by default in the working directory with no
        global config and no THREAT_COMPOSER_OUTPUT_DIR."""
        from fastmcp import FastMCP

        from threat_composer_ai.config import get_global_config
        from threat_composer_ai.mcp.tools import register_tools

        previous = get_global_config()

        def make(cwd=None, output_env=None):
            with monkeypatch.context() as m:
                m.chdir(cwd or env["work"])
                if output_env:
                    m.setenv("THREAT_COMPOSER_OUTPUT_DIR", str(output_env))
                else:
                    m.delenv("THREAT_COMPOSER_OUTPUT_DIR", raising=False)
                register_global_config(None)
                server = FastMCP("test")
                register_tools(server)

            def call(name, **arguments):
                result = asyncio.run(server.call_tool(name, arguments))
                return str(result)

            return call

        yield make
        register_global_config(previous)

    @pytest.fixture
    def tools(self, make_tools):
        return make_tools()

    @staticmethod
    def _fake_runner(output_directory, setup_ok=True):
        from unittest.mock import AsyncMock, MagicMock

        runner = MagicMock()
        runner.config.output_directory = output_directory
        runner.session_manager.session_id = "session-test"
        runner.setup.return_value = (True, None) if setup_ok else (False, "no creds")
        runner.execute_async = AsyncMock()
        return runner

    def _start_workflow(self, tools, env, runner):
        with (
            patch(
                "threat_composer_ai.mcp.tools.WorkflowRunner.create_from_params",
                return_value=runner,
            ),
            patch("threat_composer_ai.mcp.tools.WorkflowLock"),
        ):
            return tools(
                "threat_modeling_start_workflow", directory_path=str(env["work"])
            )

    def test_ai_file_access_validate_schema_reads_only_tc_json_files(
        self, make_tools, env
    ):
        tools = make_tools(output_env=env["external"])
        for name in ("external.cfg", "external.json"):
            (env["external"] / name).write_text(json.dumps({"x": MARKER}))
            text = tools(
                "threat_modeling_validate_tc_schema",
                file_path=str(env["external"] / name),
            )
            assert MARKER not in text
            assert "Only .tc.json files" in text

    def test_ai_file_access_validate_schema_does_not_follow_links(
        self, make_tools, env
    ):
        tools = make_tools(output_env=env["output"])
        (env["external"] / "data.tc.json").write_text(json.dumps({"x": MARKER}))
        _symlink(env["output"] / "data.tc.json", env["external"] / "data.tc.json")
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["output"] / "data.tc.json"),
        )
        assert MARKER not in text
        assert "Access denied" in text

    def test_ai_file_access_validate_schema_without_roots_refuses_files(
        self, tools, env
    ):
        # The startup directory is not a root, even when the file is in it.
        (env["work"] / "data.tc.json").write_text(json.dumps({"schema": 1}))
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["work"] / "data.tc.json"),
        )
        assert "No directory is allowed" in text

    def test_ai_file_access_validate_schema_server_started_in_filesystem_root(
        self, make_tools, env
    ):
        tools = make_tools(cwd="/")
        (env["external"] / "data.tc.json").write_text(
            json.dumps({"schema": 1, "threats": MARKER})
        )
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["external"] / "data.tc.json"),
        )
        assert MARKER not in text
        assert "No directory is allowed" in text

    def test_ai_file_access_validate_schema_file_outside_roots_denied(
        self, make_tools, env
    ):
        tools = make_tools(output_env=env["output"])
        (env["external"] / "data.tc.json").write_text(
            json.dumps({"schema": 1, "threats": MARKER})
        )
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["external"] / "data.tc.json"),
        )
        assert MARKER not in text
        assert "Access denied" in text

    def test_ai_file_access_validate_schema_output_dir_env_is_a_root(
        self, make_tools, env
    ):
        tools = make_tools(output_env=env["output"])
        (env["output"] / "data.tc.json").write_text(json.dumps({"schema": 1}))
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["output"] / "data.tc.json"),
        )
        assert "Validation successful" in text

    def test_ai_file_access_validate_schema_ignores_later_global_config(
        self, make_tools, env
    ):
        # Another tool can register a config after the server starts. It must
        # not widen the schema tool's roots.
        tools = make_tools(output_env=env["output"])
        register_global_config(AppConfig.create(working_directory=env["external"]))
        (env["external"] / "data.tc.json").write_text(
            json.dumps({"schema": 1, "threats": MARKER})
        )
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["external"] / "data.tc.json"),
        )
        assert MARKER not in text
        assert "Access denied" in text

    def test_ai_file_access_failed_workflow_start_adds_no_root(self, tools, env):
        runner = self._fake_runner(env["external"], setup_ok=False)
        assert "Setup failed" in self._start_workflow(tools, env, runner)
        (env["external"] / "data.tc.json").write_text(
            json.dumps({"schema": 1, "threats": MARKER})
        )
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["external"] / "data.tc.json"),
        )
        assert MARKER not in text
        assert "No directory is allowed" in text

    def test_ai_file_access_started_workflow_output_is_a_root(self, tools, env):
        runner = self._fake_runner(env["output"])
        assert "started" in self._start_workflow(tools, env, runner)
        (env["output"] / "threatmodel.tc.json").write_text(json.dumps({"schema": 1}))
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["output"] / "threatmodel.tc.json"),
        )
        assert "Validation successful" in text
        # The workflow's working directory is not added.
        (env["work"] / "data.tc.json").write_text(json.dumps({"schema": 1}))
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["work"] / "data.tc.json"),
        )
        assert "Access denied" in text

    def test_ai_file_access_validate_schema_file_errors_hide_values(
        self, make_tools, env
    ):
        tools = make_tools(output_env=env["output"])
        (env["output"] / "bad.tc.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "threats": MARKER,
                    "mitigations": [{"id": MARKER, "numericId": 1, "content": "x"}],
                }
            )
        )
        text = tools(
            "threat_modeling_validate_tc_schema",
            file_path=str(env["output"] / "bad.tc.json"),
        )
        assert "Validation failed" in text
        assert MARKER not in text

    def test_validate_schema_inline_data_errors_keep_values(self, tools):
        text = tools(
            "threat_modeling_validate_tc_schema",
            data=json.dumps({"schema": 1, "threats": "not-a-list"}),
        )
        assert "current value: not-a-list" in text

    def test_workflow_logs_need_a_workflow_output_directory(self, tools, env):
        logs = env["external"] / "logs"
        logs.mkdir()
        (logs / "app.log").write_text(MARKER)
        text = tools(
            "threat_modeling_get_workflow_logs",
            session_id="x",
            output_directory=str(env["external"]),
        )
        assert MARKER not in text
        assert "Not a workflow output directory" in text


class TestAssembleBoundaries:
    def test_component_not_read_through_swapped_link(self, env, monkeypatch):
        import threat_composer_ai.tools.contained_sandbox as backend
        from threat_composer_ai.tools.threat_composer_assemble_tc_v1_model import (
            threat_composer_assemble_tc_v1_model as assemble,
        )

        components = env["output"] / "components"
        components.mkdir()
        (components / "app.json").write_text("{}")
        (env["external"] / "app.json").write_text('{"external": "' + MARKER + '"}')
        real_resolve = backend.resolve_for_read

        def resolve_then_swap(path):
            real = real_resolve(path)
            if not components.is_symlink():
                (components / "app.json").unlink()
                components.rmdir()
                components.symlink_to(env["external"], target_is_directory=True)
            return real

        monkeypatch.setattr(backend, "resolve_for_read", resolve_then_swap)
        p = str(components / "app.json")
        result = assemble._tool_func(p, p, p, p, p, p, p, str(env["output"] / "o.json"))
        assert MARKER not in result
        assert not (env["output"] / "o.json").exists()
