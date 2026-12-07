"""A copy of what the bot prints to its console, for the admin page's read-only Server Console.

`install()` (called first thing in main.py, before any logger exists) wraps sys.stdout and
sys.stderr: everything still goes to the real console (the terminal, or journald under
systemd), and each finished line is also kept in CONSOLE, the newest MAX_LINES of them.
Colour codes are removed. The copy starts empty at each start of the process.
"""
import re
import sys
import threading
from collections import deque

MAX_LINES = 2000
MAX_LINE = 2000  # characters kept per line
ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')


class ConsoleBuffer:
    def __init__(self, max_lines: int = MAX_LINES):
        self.lines: deque[tuple[int, str]] = deque(maxlen=max_lines)
        self.seq = 0  # the number of the newest line
        self._partial: dict[str, str] = {}
        self._lock = threading.Lock()

    def feed(self, stream: str, text: str) -> None:
        """Adds what was written to `stream`; lines count once they end."""
        with self._lock:
            pending = self._partial.get(stream, "") + text
            *done, rest = pending.split("\n")
            self._partial[stream] = rest[-MAX_LINE:]
            for line in done:
                line = ANSI_RE.sub("", line).rstrip("\r")
                if "\r" in line:  # progress output redraws the line: keep the last version
                    line = line.rsplit("\r", 1)[1]
                self.seq += 1
                self.lines.append((self.seq, line[:MAX_LINE]))

    def after(self, seq: int) -> tuple[list[tuple[int, str]], int]:
        """Lines newer than `seq`, and the newest line's number."""
        with self._lock:
            return [item for item in self.lines if item[0] > seq], self.seq


CONSOLE = ConsoleBuffer()


class _Tee:
    """Writes to the real stream and copies the text into CONSOLE."""

    def __init__(self, stream, name: str):
        self._stream = stream
        self._name = name

    def write(self, text):
        written = self._stream.write(text)
        try:
            CONSOLE.feed(self._name, text)
        except Exception:
            pass  # never let the copy break printing
        return written

    def __getattr__(self, attr):  # flush, isatty, fileno, encoding, ...
        return getattr(self._stream, attr)


def install() -> None:
    """Starts copying stdout and stderr into CONSOLE (once)."""
    if not isinstance(sys.stdout, _Tee) and sys.stdout is not None:
        sys.stdout = _Tee(sys.stdout, "stdout")
    if not isinstance(sys.stderr, _Tee) and sys.stderr is not None:
        sys.stderr = _Tee(sys.stderr, "stderr")
