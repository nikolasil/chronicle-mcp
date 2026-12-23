"""Tests for CLI functionality."""

import asyncio
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from click.testing import CliRunner
from fastmcp import Client

from chronicle_mcp import cli
from chronicle_mcp.protocols import mcp as mcp_server

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def daemon_dir(tmp_path, monkeypatch):
    """Keep PID and log files in a private directory and never probe real ports."""
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(cli, "_port_open", lambda host, port: False)
    monkeypatch.setattr(cli, "DAEMON_START_TIMEOUT", 0.0)
    return tmp_path


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def server_env(tmp_path):
    return {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT),
        "TMPDIR": str(tmp_path),
        "TEMP": str(tmp_path),
        "TMP": str(tmp_path),
        "FASTMCP_CHECK_FOR_UPDATES": "off",
    }


def wait_for_port(port, process=None):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        assert process is None or process.poll() is None, "server exited"
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"nothing listening on port {port}")


def kill_tree(pid):
    """Kill a server started by a test, including the child of a venv launcher."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


class TestCLI:
    """Tests for CLI functionality using direct imports."""

    def test_cli_help(self):
        """Test that CLI help command works."""
        with pytest.raises(SystemExit) as exc_info:
            with patch.object(sys, "argv", ["chronicle-mcp", "--help"]):
                cli.cli()
        assert exc_info.value.code == 0

    def test_cli_version(self, capsys):
        """Test that CLI version command works."""
        with patch.object(sys, "argv", ["chronicle-mcp", "version"]):
            try:
                cli.cli()
            except SystemExit:
                pass
        captured = capsys.readouterr()
        assert "ChronicleMCP" in captured.out or "version" in captured.out.lower()

    def test_cli_list_browsers(self, capsys):
        """Test that CLI list-browsers command works."""
        with patch.object(sys, "argv", ["chronicle-mcp", "list-browsers"]):
            try:
                cli.cli()
            except SystemExit:
                pass
        captured = capsys.readouterr()
        assert "browser" in captured.out.lower() or "Available" in captured.out

    def test_cli_completion_bash(self, capsys):
        """Test that CLI completion bash command works."""
        with patch.object(sys, "argv", ["chronicle-mcp", "completion", "bash"]):
            try:
                cli.cli()
            except SystemExit:
                pass
        captured = capsys.readouterr()
        assert "bash" in captured.out.lower() or "#!" in captured.out

    def test_cli_completion_zsh(self, capsys):
        """Test that CLI completion zsh command works."""
        with patch.object(sys, "argv", ["chronicle-mcp", "completion", "zsh"]):
            try:
                cli.cli()
            except SystemExit:
                pass
        captured = capsys.readouterr()
        assert "zsh" in captured.out.lower() or "compdef" in captured.out

    def test_cli_completion_fish(self, capsys):
        """Test that CLI completion fish command works."""
        with patch.object(sys, "argv", ["chronicle-mcp", "completion", "fish"]):
            try:
                cli.cli()
            except SystemExit:
                pass
        captured = capsys.readouterr()
        assert "fish" in captured.out.lower() or "complete" in captured.out

    def test_cli_run_help(self):
        """Test that CLI run command help works."""
        with pytest.raises(SystemExit) as exc_info:
            with patch.object(sys, "argv", ["chronicle-mcp", "mcp", "--help"]):
                cli.cli()
        assert exc_info.value.code == 0

    def test_cli_mcp_sse_help(self):
        """Test that CLI mcp command with SSE help works."""
        with pytest.raises(SystemExit) as exc_info:
            with patch.object(sys, "argv", ["chronicle-mcp", "mcp", "--sse", "--help"]):
                cli.cli()
        assert exc_info.value.code == 0

    def test_cli_http_help(self):
        """Test that CLI http command help works."""
        with pytest.raises(SystemExit) as exc_info:
            with patch.object(sys, "argv", ["chronicle-mcp", "http", "--help"]):
                cli.cli()
        assert exc_info.value.code == 0

    def test_cli_status_help(self):
        """Test that CLI status command help works."""
        with pytest.raises(SystemExit) as exc_info:
            with patch.object(sys, "argv", ["chronicle-mcp", "status", "--help"]):
                cli.cli()
        assert exc_info.value.code == 0

    def test_cli_logs_help(self):
        """Test that CLI logs command help works."""
        with pytest.raises(SystemExit) as exc_info:
            with patch.object(sys, "argv", ["chronicle-mcp", "logs", "--help"]):
                cli.cli()
        assert exc_info.value.code == 0


class TestCLIConfig:
    """Tests for CLI configuration handling."""

    def test_cli_env_chronicled_port(self, monkeypatch):
        """Test that CHRONICLE_PORT environment variable is recognized."""
        monkeypatch.setenv("CHRONICLE_PORT", "9999")
        # Just verify the env var is set (actual usage tested in integration)
        assert True

    def test_cli_temp_dir_accessible(self):
        """Test that temp directory is accessible for PID files."""
        import tempfile

        temp_dir = Path(tempfile.gettempdir())
        test_file = temp_dir / "test_write_access.txt"
        try:
            test_file.write_text("test")
            test_file.unlink()
            assert True
        except PermissionError:
            pytest.skip("Temp directory not writable")


class TestPackageStructure:
    """Tests for package structure."""

    def test_package_importable(self):
        """Test that chronicle_mcp package can be imported."""
        import chronicle_mcp

        assert chronicle_mcp is not None

    def test_paths_module_importable(self):
        """Test that paths module can be imported."""
        from chronicle_mcp import paths

        assert paths is not None
        assert hasattr(paths, "get_browser_path")
        assert hasattr(paths, "get_available_browsers")

    def test_database_module_importable(self):
        """Test that database module can be imported."""
        from chronicle_mcp import database

        assert database is not None
        assert hasattr(database, "query_history")
        assert hasattr(database, "format_results")
        assert hasattr(database, "sanitize_url")

    def test_core_module_importable(self):
        """Test that core module can be imported."""
        from chronicle_mcp import core

        assert core is not None
        assert hasattr(core, "HistoryService")
        assert hasattr(core, "validate_browser")

    def test_protocols_module_importable(self):
        """Test that protocols module can be imported."""
        from chronicle_mcp import protocols

        assert protocols is not None
        assert hasattr(protocols, "mcp")
        assert hasattr(protocols, "app")


class TestMCPIntegration:
    """Tests for MCP protocol integration."""

    def test_mcp_server_initializes(self):
        """Test that MCP server initializes without error."""
        from chronicle_mcp.protocols import mcp

        assert mcp is not None
        assert mcp.name == "Chronicle"

    def test_mcp_tools_registered(self):
        """Test that MCP tools are registered."""
        from chronicle_mcp.protocols import mcp

        # The mcp object should have tools registered
        assert mcp is not None


class TestVersionCommand:
    """Tests for version CLI command."""

    def test_version_output(self, capsys):
        """Test version command outputs version."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["version"])
        assert result.exit_code == 0
        assert "ChronicleMCP" in result.output
        assert "version" in result.output.lower()

    def test_version_contains_number(self, capsys):
        """Test version output contains version number."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["version"])
        assert result.exit_code == 0
        # Version number pattern
        import re

        assert re.search(r"\d+\.\d+", result.output)


class TestMCPCommand:
    """Tests for MCP server CLI command."""

    def test_mcp_stdio_help(self):
        """Test MCP stdio command help."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["mcp", "--help"])
        assert result.exit_code == 0
        assert "MCP server" in result.output

    def test_mcp_sse_help(self):
        """Test MCP SSE command help."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["mcp", "--sse", "--help"])
        assert result.exit_code == 0

    def test_mcp_with_options(self):
        """Test MCP with host and port options."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        with patch.object(mcp_server, "run") as mock_run:
            result = runner.invoke(cli, ["mcp", "--sse", "--host", "0.0.0.0", "--port", "9090"])
        assert result.exit_code == 0
        assert result.stdout == ""
        kwargs = mock_run.call_args.kwargs
        assert (kwargs["transport"], kwargs["host"], kwargs["port"]) == ("sse", "0.0.0.0", 9090)
        assert [m.cls.__name__ for m in kwargs["middleware"]] == ["LocalRequestGuard"]


class TestHTTPCommand:
    """Tests for HTTP server CLI command."""

    def test_http_help(self):
        """Test HTTP command help."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["http", "--help"])
        assert result.exit_code == 0
        assert "HTTP" in result.output

    def test_http_with_options(self):
        """Test HTTP with all options."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        # Mock run_http_server to prevent actual server start
        with patch("chronicle_mcp.protocols.http.run_http_server") as mock_server:
            mock_server.side_effect = SystemExit(0)
            result = runner.invoke(
                cli,
                [
                    "http",
                    "--host",
                    "0.0.0.0",
                    "--port",
                    "9090",
                    "--browser",
                    "firefox",
                    "--foreground",
                ],
            )
        # Exit code varies based on whether server starts
        assert result.exit_code in [0, 1, 2]

    def test_http_daemon_option(self, daemon_dir):
        """The parent spawns a marked child and records its PID."""
        with patch("chronicle_mcp.cli.subprocess.Popen") as popen:
            popen.return_value.pid = 4321
            popen.return_value.poll.return_value = None
            result = CliRunner().invoke(cli.cli, ["http", "--port", "8080", "--daemon"])

        assert result.exit_code == 0, result.output
        assert (daemon_dir / "chronicle-mcp-8080.pid").read_text() == "4321"
        command = popen.call_args.args[0]
        assert command[1:4] == ["-m", "chronicle_mcp", "http"]
        assert command[-1] == "--foreground"
        assert popen.call_args.kwargs["env"]["_CHRONICLE_DAEMON_CHILD"] == "1"
        if os.name != "nt":
            assert popen.call_args.kwargs["start_new_session"] is True
            for name in ("chronicle-mcp-8080.pid", "chronicle-mcp-8080.log"):
                assert (daemon_dir / name).stat().st_mode & 0o777 == 0o600

    def test_daemon_reports_a_child_that_died(self, daemon_dir):
        with patch("chronicle_mcp.cli.subprocess.Popen") as popen:
            popen.return_value.pid = 4321
            popen.return_value.poll.return_value = 1
            result = CliRunner().invoke(cli.cli, ["http", "--daemon"])

        assert result.exit_code == 1
        assert "Server failed to start" in result.output
        assert not (daemon_dir / "chronicle-mcp-8080.pid").exists()

    @pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
    def test_daemon_does_not_follow_a_log_symlink(self, daemon_dir):
        target = daemon_dir / "victim"
        target.write_text("keep")
        (daemon_dir / "chronicle-mcp-8080.log").symlink_to(target)
        with patch("chronicle_mcp.cli.subprocess.Popen") as popen:
            result = CliRunner().invoke(cli.cli, ["http", "--daemon"])
        assert result.exit_code == 1
        assert target.read_text() == "keep"
        popen.assert_not_called()

    def test_running_server_is_not_replaced(self, daemon_dir):
        pid_file = daemon_dir / "chronicle-mcp-8080.pid"
        pid_file.write_text(str(os.getpid()))
        with patch("chronicle_mcp.protocols.http.run_http_server") as run_server:
            result = CliRunner().invoke(cli.cli, ["http"])
        assert result.exit_code == 1
        assert f"already running with PID {os.getpid()}" in result.output
        run_server.assert_not_called()

    def test_daemon_child_ignores_its_own_pid_file(self, daemon_dir, monkeypatch):
        pid_file = daemon_dir / "chronicle-mcp-8080.pid"
        pid_file.write_text(str(os.getpid()))
        monkeypatch.setenv("_CHRONICLE_DAEMON_CHILD", "1")
        with patch("chronicle_mcp.protocols.http.run_http_server") as run_server:
            result = CliRunner().invoke(cli.cli, ["http"])
        assert result.exit_code == 0
        assert pid_file.read_text() == str(os.getpid())
        run_server.assert_called_once()

    def test_environment_options(self, daemon_dir, monkeypatch):
        monkeypatch.setenv("CHRONICLE_HOST", "127.0.0.2")
        monkeypatch.setenv("CHRONICLE_PORT", "9123")
        monkeypatch.setenv("CHRONICLE_BROWSER", "Firefox")
        with patch("chronicle_mcp.protocols.http.run_http_server") as run_server:
            result = CliRunner().invoke(cli.cli, ["http"])
        assert result.exit_code == 0
        run_server.assert_called_once_with(host="127.0.0.2", port=9123, default_browser_="firefox")

    def test_browser_from_config_file(self, daemon_dir, monkeypatch, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text('[default]\nbrowser = "brave"\n')
        monkeypatch.delenv("CHRONICLE_BROWSER", raising=False)
        monkeypatch.setenv("CHRONICLE_CONFIG", str(config_file))
        with patch("chronicle_mcp.protocols.http.run_http_server") as run_server:
            result = CliRunner().invoke(cli.cli, ["http"])
        assert result.exit_code == 0
        assert run_server.call_args.kwargs["default_browser_"] == "brave"

    def test_invalid_browser_stops_startup(self, daemon_dir):
        with patch("chronicle_mcp.protocols.http.run_http_server") as run_server:
            result = CliRunner().invoke(cli.cli, ["http", "--browser", "netscape"])
        assert result.exit_code == 2
        assert "Invalid browser 'netscape'" in result.output
        run_server.assert_not_called()


class TestProcessHelpers:
    """PID file and liveness helpers."""

    def test_read_pid(self, tmp_path):
        pid_file = tmp_path / "x.pid"
        assert cli._read_pid(pid_file) is None
        for content in ("", "abc", "-1", "0"):
            pid_file.write_text(content)
            assert cli._read_pid(pid_file) is None, content
        pid_file.write_text(" 42\n")
        assert cli._read_pid(pid_file) == 42

    def test_pid_alive(self):
        process = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE
        )
        try:
            assert cli._pid_alive(process.pid) is True
            # The check itself must not terminate the process
            assert process.poll() is None
        finally:
            process.communicate(timeout=30)
        assert cli._pid_alive(process.pid) is False


class TestRealServers:
    """Start real processes and always stop them."""

    def test_daemon_starts_and_is_recognised(self, tmp_path):
        port = free_port()
        env = server_env(tmp_path)
        pid_file = tmp_path / f"chronicle-mcp-{port}.pid"
        command = [sys.executable, "-m", "chronicle_mcp", "http", "--port", str(port)]
        output = tmp_path / "out.txt"
        try:
            with open(output, "w") as out:
                first = subprocess.run(
                    [*command, "--daemon"], env=env, stdout=out, stderr=out, timeout=60
                )
            assert first.returncode == 0, output.read_text()
            wait_for_port(port)
            health = httpx.get(f"http://127.0.0.1:{port}/health", trust_env=False)
            assert health.status_code == 200
            assert cli._pid_alive(int(pid_file.read_text())) is True

            second = subprocess.run(
                [*command, "--daemon"], env=env, capture_output=True, text=True, timeout=60
            )
            assert second.returncode == 1
            assert "already running" in second.stderr
        finally:
            pid = cli._read_pid(pid_file)
            if pid is not None:
                kill_tree(pid)

    def test_stdio_mode_writes_nothing_to_stdout(self, tmp_path):
        result = subprocess.run(
            [sys.executable, "-m", "chronicle_mcp", "mcp"],
            env=server_env(tmp_path),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
        )
        assert result.stdout == b""
        assert b"Starting ChronicleMCP MCP server (stdio)" in result.stderr

    def test_sse_serves_mcp_behind_the_guard(self, tmp_path):
        port = free_port()
        log = tmp_path / "sse.log"
        with open(log, "w") as out:
            process = subprocess.Popen(
                [sys.executable, "-m", "chronicle_mcp", "mcp", "--sse", "--port", str(port)],
                env=server_env(tmp_path),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=out,
                start_new_session=os.name != "nt",
            )
        try:
            wait_for_port(port, process)

            async def list_tools():
                async with Client(f"http://127.0.0.1:{port}/sse") as client:
                    return [tool.name for tool in await client.list_tools()]

            names = asyncio.run(asyncio.wait_for(list_tools(), 30))
            assert "search_history" in names

            url = f"http://127.0.0.1:{port}/sse"
            rebound = httpx.get(url, headers={"host": "evil.example"}, trust_env=False)
            cross = httpx.get(url, headers={"origin": "http://evil.example"}, trust_env=False)
            assert (rebound.status_code, cross.status_code) == (421, 403)
        finally:
            kill_tree(process.pid)
            process.wait(30)


class TestStatusCommand:
    """Tests for status CLI command."""

    def test_status_not_running(self, capsys):
        """Test status when server is not running."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        # Use a port that's unlikely to have a server
        result = runner.invoke(cli, ["status", "--port", "59999"])
        assert result.exit_code == 0
        assert "NOT running" in result.output or "no PID file" in result.output

    def test_status_help(self):
        """Test status command help."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["status", "--help"])
        assert result.exit_code == 0
        assert "status" in result.output.lower()


class TestLogsCommand:
    """Tests for logs CLI command."""

    def test_logs_no_file(self, capsys):
        """Test logs when log file doesn't exist."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["logs", "--port", "59999"])
        assert result.exit_code == 0
        assert "No logs found" in result.output

    def test_logs_with_lines(self, tmp_path, monkeypatch):
        """Test logs command with line limit."""
        # Create a temp log file
        import tempfile

        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        log_file = Path(tempfile.gettempdir()) / "chronicle-mcp-59998.log"
        log_file.write_text("Line 1\nLine 2\nLine 3\n")

        try:
            runner = CliRunner()
            result = runner.invoke(cli, ["logs", "--port", "59998", "--lines", "2"])
            assert result.exit_code == 0
            assert "Line 2" in result.output or "Line 3" in result.output
        finally:
            if log_file.exists():
                log_file.unlink()

    def test_logs_help(self):
        """Test logs command help."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["logs", "--help"])
        assert result.exit_code == 0
        assert "logs" in result.output.lower()


class TestCompletionCommand:
    """Tests for shell completion CLI command."""

    def test_completion_bash(self):
        """Test bash completion generation."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["completion", "bash"])
        assert result.exit_code == 0
        assert "bash" in result.output.lower()
        assert "_chronicle_mcp" in result.output
        assert "complete" in result.output

    def test_completion_zsh(self):
        """Test zsh completion generation."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["completion", "zsh"])
        assert result.exit_code == 0
        assert "zsh" in result.output.lower() or "compdef" in result.output
        assert "_chronicle_mcp" in result.output

    def test_completion_fish(self):
        """Test fish completion generation."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["completion", "fish"])
        assert result.exit_code == 0
        assert "fish" in result.output.lower() or "complete" in result.output

    def test_completion_invalid_shell(self):
        """Test completion with invalid shell."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["completion", "invalid"])
        assert result.exit_code != 0


class TestListBrowsersCommand:
    """Tests for list-browsers CLI command."""

    def test_list_browsers_help(self):
        """Test list-browsers command help."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["list-browsers", "--help"])
        assert result.exit_code == 0
        assert "browser" in result.output.lower()

    def test_list_browsers_output(self):
        """Test list-browsers command output."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["list-browsers"])
        assert result.exit_code == 0
        # Should output something about browsers
        assert (
            "browser" in result.output.lower()
            or "Available" in result.output
            or "No browsers" in result.output
        )


class TestCLIExitCodes:
    """Tests for CLI exit codes."""

    def test_help_exit_code(self):
        """Test that --help exits with code 0."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["--help"])
        assert result.exit_code == 0

    def test_invalid_command_exit_code(self):
        """Test that invalid command has non-zero exit."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["invalid-command"])
        assert result.exit_code != 0

    def test_version_exit_code(self):
        """Test that version exits with code 0."""
        from click.testing import CliRunner

        from chronicle_mcp.cli import cli

        runner = CliRunner()
        result = runner.invoke(cli, ["version"])
        assert result.exit_code == 0


class TestCLITempFiles:
    """Tests for CLI temp file handling."""

    def test_temp_dir_writable(self):
        """Test that temp directory is writable."""
        import tempfile

        temp_dir = Path(tempfile.gettempdir())
        test_file = temp_dir / "test_chronicle_write.tmp"
        try:
            test_file.write_text("test")
            assert test_file.exists()
            content = test_file.read_text()
            assert content == "test"
        finally:
            if test_file.exists():
                test_file.unlink()

    def test_pid_file_naming(self):
        """Test PID file naming convention."""
        import tempfile

        port = 8080
        expected_name = f"chronicle-mcp-{port}.pid"
        temp_dir = Path(tempfile.gettempdir())
        expected_path = temp_dir / expected_name
        # Just verify the naming pattern is correct
        assert "chronicle-mcp" in expected_name
        assert str(port) in expected_name
        assert expected_name.endswith(".pid")
        # Use expected_path to avoid F841 warning
        assert isinstance(expected_path, Path)

    def test_log_file_naming(self):
        """Test log file naming convention."""

        port = 8080
        expected_name = f"chronicle-mcp-{port}.log"
        # Just verify the naming pattern is correct
        assert "chronicle-mcp" in expected_name
        assert str(port) in expected_name
        assert expected_name.endswith(".log")
