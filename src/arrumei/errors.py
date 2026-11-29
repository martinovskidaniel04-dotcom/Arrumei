"""Exception hierarchy for errors that are reported to the user."""

from __future__ import annotations


class ArrumeiError(Exception):
    """Base class for expected errors, shown to the user without a traceback."""


class ConfigError(ArrumeiError):
    """The rules configuration is missing, unreadable or invalid."""


class UnsafeTargetError(ArrumeiError):
    """The requested target folder is not safe to organize."""


class UnsafePathError(ArrumeiError):
    """A path would escape the target folder."""


class MoveError(ArrumeiError):
    """A single file could not be moved."""


class JournalError(ArrumeiError):
    """The execution log is unreadable or corrupted."""


class NothingToUndoError(ArrumeiError):
    """There is no execution left to undo."""
