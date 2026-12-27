"""Logging helpers for the Stash raw plugin interface.

Stash reads stderr lines prefixed with \\x01<level>\\x02 and shows them in its log.
The level 'p' reports task progress (0.0 - 1.0).
"""

import sys


def _write(level, message):
    for line in str(message).splitlines() or [""]:
        sys.stderr.write("\x01" + level + "\x02" + line + "\n")
    sys.stderr.flush()


def trace(message):
    _write("t", message)


def debug(message):
    _write("d", message)


def info(message):
    _write("i", message)


def warning(message):
    _write("w", message)


def error(message):
    _write("e", message)


def progress(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return
    value = min(max(value, 0.0), 1.0)
    _write("p", "%.4f" % value)
