"""
Unix/Linux/macOS PTY implementation.
"""

import asyncio
import errno
import logging
import os
import shlex
import signal
import struct
import subprocess

try:
    import fcntl
    import pty
    import termios
except ImportError:
    fcntl = None
    pty = None
    termios = None

from .. import constants
from .base import PTY

logger = logging.getLogger(__name__)


class UnixPTY(PTY):
    """Unix/Linux/macOS PTY implementation."""

    def __init__(self, rows: int = constants.DEFAULT_TERMINAL_HEIGHT, cols: int = constants.DEFAULT_TERMINAL_WIDTH):
        self.master_fd, self.slave_fd = pty.openpty()
        logger.info(f"Created PTY: master_fd={self.master_fd}, slave_fd={self.slave_fd}")

        # set non-blocking
        flags = fcntl.fcntl(self.master_fd, fcntl.F_GETFL)
        fcntl.fcntl(self.master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)

        # One unbuffered file object for both directions; closing it closes master_fd.
        self.master_file = os.fdopen(self.master_fd, "rb+", buffering=0)
        self._process: subprocess.Popen | None = None
        self.resize(rows, cols)

    @property
    def closed(self) -> bool:
        return self.master_file.closed

    def read_bytes(self, size: int) -> bytes:
        """What the child has written, up to size; empty when it has written nothing (non-blocking)."""
        return self.master_file.read(size) or b""

    def write_bytes(self, data: bytes) -> int:
        """Send bytes to the child; a full PTY buffer takes none of them (non-blocking)."""
        return self.master_file.write(data) or 0

    def resize(self, rows: int, cols: int) -> None:
        """Resize the terminal using TIOCSWINSZ ioctl."""
        if self.closed:
            return

        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)

    def close(self) -> None:
        """Hang up: SIGHUP the child's process group, as a terminal going away does, then close both ends."""
        if self.closed:
            return
        logger.info(f"Closing PTY: master_fd={self.master_fd}, slave_fd={self.slave_fd}")

        if self._process is not None:
            try:
                os.killpg(os.getpgid(self._process.pid), signal.SIGHUP)
            except OSError as e:  # the child, and its group, may be gone already
                logger.info(f"Could not send SIGHUP to process group: {e}")

        try:
            asyncio.get_running_loop().remove_reader(self.master_fd)
        except RuntimeError:
            pass  # closed outside the event loop, so nothing there waits on it

        if self.slave_fd is not None:
            os.close(self.slave_fd)
            self.slave_fd = None
        self.master_file.close()

    def environment(self, owned: dict[str, str] | None = None) -> dict[str, str]:
        """The base environment, in a UTF-8 locale unless the caller chose one."""
        return super().environment(owned) | {"LC_ALL": os.environ.get("LC_ALL", "en_US.UTF-8")}

    def spawn_process(self, command: str | list[str], env: dict[str, str]) -> subprocess.Popen:
        """Spawn a process attached to this PTY; a string command is split like a shell would."""

        def preexec_fn():
            """Set up the child process to use PTY as controlling terminal."""
            # Create new session and become process group leader
            os.setsid()

            # Make the PTY the controlling terminal
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        process = subprocess.Popen(
            command if isinstance(command, list) else shlex.split(command),
            shell=False,
            stdin=self.slave_fd,
            stdout=self.slave_fd,
            stderr=self.slave_fd,
            preexec_fn=preexec_fn,
            env=env,
        )

        # Close slave fd in parent (child has its own copy)
        os.close(self.slave_fd)
        self.slave_fd = None

        # Store process reference for cleanup
        self._process = process

        return process

    async def read_bytes_async(self, size: int = constants.DEFAULT_PTY_BUFFER_SIZE) -> bytes:
        """
        Async read from PTY using efficient file descriptor monitoring.

        Uses loop.add_reader() with file descriptors for maximum efficiency on Unix.
        This is the most performant approach since Unix supports select/poll on PTY fds.
        """
        if self.closed:
            return b""

        loop = asyncio.get_running_loop()
        # Use asyncio's add_reader for efficient async I/O
        future = loop.create_future()

        def read_ready():
            loop.remove_reader(self.master_fd)
            # A readiness callback may already be queued when its future is cancelled.
            if future.done():
                return
            # Drain everything available (up to size) in this one wakeup:
            # one add_reader round-trip per burst, not per 4KB chunk, keeps
            # a flooding child from blocking on a slowly-drained PTY.
            parts = []
            total = 0
            try:
                while total < size:
                    data = os.read(self.master_fd, size - total)
                    if not data:
                        break
                    parts.append(data)
                    total += len(data)
            except BlockingIOError:
                pass
            except OSError as e:
                if e.errno in (errno.EBADF, errno.EINVAL):
                    # Mark as closed by closing the file
                    self.master_file.close()
            future.set_result(b"".join(parts))

        loop.add_reader(self.master_fd, read_ready)
        try:
            return await future
        finally:
            # close() already unregistered it; the descriptor may now belong to another cable.
            if not self.closed:
                loop.remove_reader(self.master_fd)
