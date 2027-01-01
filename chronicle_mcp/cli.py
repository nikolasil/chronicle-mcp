"""Command-line interface for ChronicleMCP."""

import logging
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import click

from chronicle_mcp.config import apply_env_overrides, get_version, load_config
from chronicle_mcp.core.exceptions import ValidationError
from chronicle_mcp.core.validation import validate_browser
from chronicle_mcp.paths import get_available_browsers, get_profiles


def ensure_logging() -> None:
    """Ensure logging is configured before use."""
    import logging

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )


logger = logging.getLogger(__name__)

# Set for the process spawned by `http --daemon`, whose PID is already in the PID file
_DAEMON_CHILD_ENV = "_CHRONICLE_DAEMON_CHILD"
DAEMON_START_TIMEOUT = 10.0


def _read_pid(pid_file: Path) -> int | None:
    """Return the PID stored in the file, or None if it is missing or corrupt."""
    try:
        pid = int(pid_file.read_text().strip())
    except (OSError, ValueError):
        return None
    return pid if 0 < pid < 2**32 else None


def _pid_alive(pid: int) -> bool:
    """Check whether a process exists, without signalling it."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        synchronize = 0x00100000
        wait_timeout = 0x102
        error_access_denied = 5

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return ctypes.get_last_error() == error_access_denied
        try:
            return bool(kernel32.WaitForSingleObject(handle, 0) == wait_timeout)
        finally:
            kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except (OSError, OverflowError):
            return False
        return True


def _open_private(path: Path) -> int:
    """Open a file for writing, readable by the owner only, refusing symlinks on POSIX."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    if sys.platform != "win32":
        try:
            # The mode above is ignored for a file that already exists
            os.fchmod(fd, 0o600)
        except OSError:
            os.close(fd)
            raise
    return fd


def _port_open(host: str, port: int) -> bool:
    target = {"0.0.0.0": "127.0.0.1", "": "127.0.0.1", "::": "::1"}.get(host, host)
    try:
        with socket.create_connection((target, port), timeout=0.2):
            return True
    except OSError:
        return False


def _start_daemon(host: str, port: int, browser: str, pid_file: Path, log_file: Path) -> None:
    cmd = [
        sys.executable,
        "-m",
        "chronicle_mcp",
        "http",
        "--host",
        host,
        "--port",
        str(port),
        "--browser",
        browser,
        "--foreground",
    ]
    env = {**os.environ, _DAEMON_CHILD_ENV: "1"}

    if _port_open(host, port):
        click.echo(f"Port {port} is already in use", err=True)
        sys.exit(1)

    try:
        with os.fdopen(_open_private(log_file), "w") as log:
            if sys.platform == "win32":
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    env=env,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW,
                )
            else:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    env=env,
                    start_new_session=True,
                )
        with os.fdopen(_open_private(pid_file), "w") as f:
            f.write(str(proc.pid))
    except OSError as e:
        click.echo(f"Failed to start server in background: {e}", err=True)
        sys.exit(1)

    deadline = time.monotonic() + DAEMON_START_TIMEOUT
    while proc.poll() is None and time.monotonic() < deadline:
        if _port_open(host, port):
            break
        time.sleep(0.1)

    if proc.poll() is not None:
        pid_file.unlink(missing_ok=True)
        click.echo(f"Server failed to start (see log file: {log_file})", err=True)
        sys.exit(1)

    click.echo(f"Server started in background (PID file: {pid_file})")


def _resolve_browser(browser: str | None) -> str:
    """Pick the default browser: option or environment, then config file, then chrome."""
    name = browser or apply_env_overrides(load_config()).default_browser or "chrome"
    try:
        return validate_browser(name)
    except ValidationError as e:
        raise click.BadParameter(e.message, param_hint="--browser") from e


@click.group()
@click.version_option()
@click.option("-q", "--quiet", is_flag=True, help="Suppress output")
@click.option("-v", "--verbose", count=True, help="Increase verbosity (-v, -vv, -vvv)")
@click.pass_context  # type: ignore[untyped-decorator]
def cli(ctx: click.Context, quiet: bool, verbose: int) -> None:
    """ChronicleMCP - MCP server for secure local browser history access."""
    ctx.ensure_object(dict)
    ctx.obj["quiet"] = quiet
    ctx.obj["verbose"] = verbose
    if quiet:
        import logging

        logging.getLogger().setLevel(logging.ERROR)
    elif verbose > 0:
        import logging

        level = {1: logging.INFO, 2: logging.DEBUG}.get(verbose, logging.DEBUG)
        logging.getLogger().setLevel(level)


@cli.command("version")  # type: ignore[untyped-decorator]
@click.pass_context  # type: ignore[untyped-decorator]
def version_command(ctx: click.Context) -> None:
    """Show the version of ChronicleMCP."""
    version = get_version()
    click.echo(f"ChronicleMCP version: {version}")


@cli.command("mcp")  # type: ignore[untyped-decorator]
@click.option(  # type: ignore[untyped-decorator]
    "--sse",
    is_flag=True,
    default=False,
    help="Use SSE (Server-Sent Events) transport instead of stdio",
)
@click.option(  # type: ignore[untyped-decorator]
    "--host",
    default="127.0.0.1",
    envvar="CHRONICLE_HOST",
    help="Host to bind to (only for SSE mode)",
)
@click.option(  # type: ignore[untyped-decorator]
    "--port",
    type=int,
    default=8080,
    envvar="CHRONICLE_PORT",
    help="Port to bind to (only for SSE mode)",
)
@click.pass_context  # type: ignore[untyped-decorator]
def mcp_command(ctx: click.Context, sse: bool, host: str, port: int) -> None:
    """Run the MCP server for AI assistants."""
    # stdout carries the JSON-RPC stream in stdio mode, so messages go to stderr
    if sse:
        from chronicle_mcp.protocols.http import run_mcp_sse_server

        click.echo(f"Starting ChronicleMCP MCP server (SSE) on {host}:{port}...", err=True)
        run_mcp_sse_server(host=host, port=port)
    else:
        from chronicle_mcp.protocols.mcp import mcp

        click.echo("Starting ChronicleMCP MCP server (stdio)...", err=True)
        mcp.run()


@cli.command("http")  # type: ignore[untyped-decorator]
@click.option(  # type: ignore[untyped-decorator]
    "--host",
    default="127.0.0.1",
    envvar="CHRONICLE_HOST",
    help="Host to bind HTTP server to",
)
@click.option(  # type: ignore[untyped-decorator]
    "--port",
    type=int,
    default=8080,
    envvar="CHRONICLE_PORT",
    help="Port to bind HTTP server to",
)
@click.option(  # type: ignore[untyped-decorator]
    "--browser",
    default=None,
    envvar="CHRONICLE_BROWSER",
    help="Default browser to use [default: config file, then chrome]",
)
@click.option(  # type: ignore[untyped-decorator]
    "--foreground/--daemon",
    default=True,
    help="Run in foreground or as daemon",
)
@click.pass_context  # type: ignore[untyped-decorator]
def http_command(
    ctx: click.Context,
    host: str,
    port: int,
    browser: str | None,
    foreground: bool,
) -> None:
    """Run the HTTP REST API server."""
    from chronicle_mcp.protocols.http import run_http_server

    browser = _resolve_browser(browser)
    pid_file = Path(tempfile.gettempdir()) / f"chronicle-mcp-{port}.pid"
    log_file = Path(tempfile.gettempdir()) / f"chronicle-mcp-{port}.log"

    # The daemon child must not mistake its own PID file for another server
    if os.environ.pop(_DAEMON_CHILD_ENV, None) is None and pid_file.exists():
        old_pid = _read_pid(pid_file)
        if old_pid is not None and _pid_alive(old_pid):
            click.echo(f"Server already running with PID {old_pid}", err=True)
            sys.exit(1)
        pid_file.unlink(missing_ok=True)

    if not foreground:
        _start_daemon(host, port, browser, pid_file, log_file)
        return

    click.echo(f"Starting ChronicleMCP HTTP server on {host}:{port}")
    run_http_server(host=host, port=port, default_browser_=browser)


@cli.command("status")  # type: ignore[untyped-decorator]
@click.option(  # type: ignore[untyped-decorator]
    "--port",
    type=int,
    default=8080,
    envvar="CHRONICLE_PORT",
    help="Port to check",
)
@click.pass_context  # type: ignore[untyped-decorator]
def status_command(ctx: click.Context, port: int) -> None:
    """Check if the HTTP server is running."""
    pid_file = Path(tempfile.gettempdir()) / f"chronicle-mcp-{port}.pid"

    if not pid_file.exists():
        click.echo(f"ChronicleMCP is NOT running (no PID file at {pid_file})")
        return

    pid = _read_pid(pid_file)
    if pid is None:
        click.echo(f"ChronicleMCP is NOT running (unreadable PID file at {pid_file})")
    elif _pid_alive(pid):
        click.echo(f"ChronicleMCP is running (PID: {pid})")
    else:
        click.echo(f"ChronicleMCP is NOT running (stale PID file, PID: {pid})")


@cli.command("logs")  # type: ignore[untyped-decorator]
@click.option(  # type: ignore[untyped-decorator]
    "--port",
    type=int,
    default=8080,
    envvar="CHRONICLE_PORT",
    help="Port to get logs from",
)
@click.option(  # type: ignore[untyped-decorator]
    "--lines",
    type=int,
    default=50,
    help="Number of lines to show",
)
@click.pass_context  # type: ignore[untyped-decorator]
def logs_command(ctx: click.Context, port: int, lines: int) -> None:
    """Show logs from the HTTP server."""
    log_file = Path(tempfile.gettempdir()) / f"chronicle-mcp-{port}.log"

    if not log_file.exists():
        click.echo(f"No logs found for port {port}")
        return

    content = log_file.read_text()
    all_lines = content.split("\n")
    recent_lines = all_lines[-lines:] if lines else all_lines
    click.echo("\n".join(recent_lines))


@cli.command("completion")  # type: ignore[untyped-decorator]
@click.argument("shell", type=click.Choice(["bash", "zsh", "fish"]))  # type: ignore[untyped-decorator]
@click.pass_context  # type: ignore[untyped-decorator]
def completion_command(ctx: click.Context, shell: str) -> None:
    """Generate shell completion script."""
    if shell == "bash":
        click.echo("""#!/usr/bin/env bash
# chronicle-mcp bash completion

_chronicle_mcp_completions() {
    local cur prev words cword
    _init_completion || return
    if [[ "$cur" == "--"* ]]; then
        COMPREPLY=( $(compgen -W "--help --version --host --port --browser --sse --foreground --daemon" -- "$cur") )
    else
        COMPREPLY=( $(compgen -W "mcp http status logs completion version list-browsers" -- "$cur") )
    fi
}
complete -F _chronicle_mcp_completions chronicle-mcp
""")
    elif shell == "zsh":
        click.echo("""#compdef chronicle-mcp
# chronicle-mcp zsh completion

_chronicle_mcp() {
    local -a options
    options=(
        "--help:Show help"
        "--version:Show version"
        "--host:Host to bind"
        "--port:Port to bind"
        "--browser:Default browser"
        "--sse:Use SSE transport"
    )
    _describe -t command 'chronicle-mcp command' options
}
compdef _chronicle_mcp chronicle-mcp
""")
    elif shell == "fish":
        click.echo("""# chronicle-mcp fish completion
complete -c chronicle-mcp -f -a "(chronicle-mcp mcp http status logs completion version list-browsers)"
complete -c chronicle-mcp -l help -d "Show help"
complete -c chronicle-mcp -l version -d "Show version"
complete -c chronicle-mcp -l host -d "Host to bind"
complete -c chronicle-mcp -l port -d "Port to bind"
complete -c chronicle-mcp -l browser -d "Default browser"
complete -c chronicle-mcp -l sse -d "Use SSE transport"
""")


@cli.command("list-browsers")  # type: ignore[untyped-decorator]
@click.pass_context  # type: ignore[untyped-decorator]
def list_browsers_command(ctx: click.Context) -> None:
    """List available browsers on the system."""
    browsers = get_available_browsers()
    if browsers:
        click.echo("Available browsers:")
        for browser in browsers:
            click.echo(f"  - {browser}")
            profiles = get_profiles(browser)
            if len(profiles) > 1:
                for profile in profiles:
                    click.echo(f"      {profile['browser']} ({profile['name']})")
    else:
        click.echo("No browsers with history found on this system")
