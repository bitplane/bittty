"""
Windows PTY implementation using pywinpty.
"""

import asyncio
import logging

try:
    import winpty
except ImportError:
    winpty = None

from .. import constants
from .base import PTY

logger = logging.getLogger(__name__)


def environment_block(env: dict[str, str]) -> str:
    """winpty takes the environment as a null-separated "KEY=VALUE" block."""
    return "".join(f"{key}={value}\0" for key, value in env.items())


class WinptyProcess:
    """The child on a winpty PTY, offering the Popen method the board uses: poll()."""

    def __init__(self, pty):
        self.pty = pty
        self.returncode: int | None = None

    def poll(self) -> int | None:
        """The exit status, or None while the process runs."""
        if self.returncode is None and not self.pty.isalive():
            self.returncode = self.pty.get_exitstatus()
        return self.returncode


class WindowsPTY(PTY):
    """Windows PTY implementation using pywinpty.

    winpty is text-only: received text is re-encoded so the host line is bytes on every
    platform, and write() passes text straight through.
    """

    def __init__(self, rows: int = constants.DEFAULT_TERMINAL_HEIGHT, cols: int = constants.DEFAULT_TERMINAL_WIDTH):
        if not winpty:
            raise OSError("pywinpty not installed. Install with: pip install pywinpty")

        self._pty = winpty.PTY(cols, rows)
        self._process: WinptyProcess | None = None
        self._unplugged = False

    @property
    def closed(self) -> bool:
        """Unplugged, or its child has exited. Before the spawn there is no child to ask."""
        return self._unplugged or (self._process is not None and not self._pty.isalive())

    def close(self) -> None:
        """Unplug; winpty has no explicit close, and the child's death ends the PTY."""
        self._unplugged = True

    def write(self, data: str) -> int:
        """Write string data directly to winpty (text mode)."""
        if self.closed:
            return 0
        return self._pty.write(data)

    def read_bytes(self, size: int) -> bytes:
        """pywinpty exposes decoded text: re-encode it so the host line is bytes on every platform."""
        if self.closed:
            return b""
        return self._pty.read(size).encode()

    async def read_bytes_async(self, size: int = constants.DEFAULT_PTY_BUFFER_SIZE) -> bytes:
        """Read on a worker thread, winpty having no descriptor to wait on; a failure unplugs the cable."""
        return await asyncio.get_running_loop().run_in_executor(None, self.read_bytes, size)

    def write_bytes(self, data: bytes) -> int:
        """Pass protocol bytes through winpty's text-only input, one character per byte.

        These are raw protocol bytes (X10 mouse reports, eight-bit Meta), not UTF-8:
        latin-1 keeps every byte value instead of replacing the high ones.
        """
        return self.write(data.decode("latin-1"))

    def resize(self, rows: int, cols: int) -> None:
        """Resize the terminal."""
        self._pty.set_size(cols, rows)

    def spawn_process(self, command: str, env: dict[str, str]) -> WinptyProcess:
        """Spawn a process attached to this PTY."""
        self._pty.spawn(command, env=environment_block(env))
        self._process = WinptyProcess(self._pty)
        return self._process
