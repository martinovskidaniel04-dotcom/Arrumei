"""Turns a scan into a deterministic plan of file moves."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path, PurePosixPath

from arrumei.config import Rules, normalize_name
from arrumei.fileops import COMPOUND_EXTENSIONS, lexists, numbered_name
from arrumei.hashing import sha256_file
from arrumei.safety import OpenFileProbe
from arrumei.scanner import FileInfo, ScanResult, SkippedFile, scan

#: Folder used by ``--by-date`` when a timestamp cannot be converted.
UNKNOWN_DATE_FOLDER = PurePosixPath("sem-data")


@dataclass(frozen=True)
class Options:
    """User choices that shape the plan.

    Attributes:
        by_date: Add ``YYYY/MM`` subfolders based on the modification time.
        recursive: Include files from subfolders.
        move_duplicates: Send duplicates to the duplicates folder.
        ignore: Extra glob patterns to leave untouched.
    """

    by_date: bool = False
    recursive: bool = False
    move_duplicates: bool = False
    ignore: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable view of the options."""
        return {
            "by_date": self.by_date,
            "recursive": self.recursive,
            "move_duplicates": self.move_duplicates,
            "ignore": list(self.ignore),
        }


class ActionKind(Enum):
    """What a move is for."""

    ORGANIZE = "organize"
    DUPLICATE = "duplicate"


@dataclass(frozen=True)
class MoveAction:
    """A single planned move.

    Attributes:
        file: The file to move.
        destination: Destination relative to the target folder.
        folder: Top-level destination folder (category or duplicates folder).
        kind: Whether the file is organized or set aside as a duplicate.
        duplicate_of: Relative path of the original, if this is a duplicate.
        renamed: True if a numeric suffix was added to avoid a conflict.
    """

    file: FileInfo
    destination: PurePosixPath
    folder: str
    kind: ActionKind = ActionKind.ORGANIZE
    duplicate_of: PurePosixPath | None = None
    renamed: bool = False


@dataclass
class Plan:
    """Everything that would be done to a folder.

    Attributes:
        root: Absolute target folder.
        rules: Rules used to build the plan.
        options: Options used to build the plan.
        actions: Moves, in execution order.
        skipped: Files left untouched.
        hashed: How many files had their SHA-256 computed.
    """

    root: Path
    rules: Rules
    options: Options
    actions: list[MoveAction] = field(default_factory=list)
    skipped: list[SkippedFile] = field(default_factory=list)
    hashed: int = 0

    @property
    def analyzed(self) -> int:
        """Number of files examined (moved or skipped)."""
        return len(self.actions) + len(self.skipped)

    @property
    def total_bytes(self) -> int:
        """Size of every file to be moved."""
        return sum(action.file.size for action in self.actions)

    @property
    def duplicates(self) -> list[MoveAction]:
        """Actions whose file duplicates another one."""
        return [action for action in self.actions if action.duplicate_of is not None]

    @property
    def duplicate_bytes(self) -> int:
        """Space that deleting the duplicates would free."""
        return sum(action.file.size for action in self.duplicates)

    def grouped(self) -> list[tuple[str, list[MoveAction]]]:
        """Group actions by destination folder, in the rules' display order."""
        groups: dict[str, list[MoveAction]] = defaultdict(list)
        for action in self.actions:
            groups[action.folder].append(action)
        order = {name: index for index, name in enumerate(self.rules.folder_order)}
        return sorted(groups.items(), key=lambda item: order.get(item[0], len(order)))


class NameAllocator:
    """Pick destination names that are free on disk and within the plan.

    Names are compared ignoring case and Unicode form, so the plan is safe
    on case-insensitive filesystems (Windows, macOS).
    """

    def __init__(self, root: Path, compound_extensions: Iterable[str] = COMPOUND_EXTENSIONS):
        self._root = root
        self._compound = tuple(compound_extensions)
        self._reserved: set[str] = set()

    def allocate(self, desired: PurePosixPath) -> tuple[PurePosixPath, bool]:
        """Reserve ``desired`` or the first free ``name (n).ext`` variant.

        Args:
            desired: Wanted destination, relative to the root.

        Returns:
            The reserved path and whether it had to be renamed.
        """
        candidate = desired
        counter = 0
        while self._is_taken(candidate):
            counter += 1
            candidate = desired.with_name(numbered_name(desired.name, counter, self._compound))
        self._reserved.add(normalize_name(candidate.as_posix()))
        return candidate, counter > 0

    def _is_taken(self, relative: PurePosixPath) -> bool:
        if normalize_name(relative.as_posix()) in self._reserved:
            return True
        return lexists(self._root.joinpath(*relative.parts))


def date_folder(mtime: float) -> PurePosixPath:
    """Return the ``YYYY/MM`` folder for a modification time (local time).

    Args:
        mtime: Seconds since the epoch.

    Returns:
        For example ``2024/03``.
    """
    try:
        moment = datetime.fromtimestamp(mtime)
    except (OverflowError, OSError, ValueError):
        return UNKNOWN_DATE_FOLDER
    return PurePosixPath(f"{moment.year:04d}", f"{moment.month:02d}")


@dataclass(frozen=True)
class DuplicateIndex:
    """Result of duplicate detection.

    Attributes:
        originals: Maps each duplicate candidate to the file it duplicates.
        hashed: How many files were hashed.
    """

    originals: Mapping[PurePosixPath, PurePosixPath]
    hashed: int


def find_duplicates(
    candidates: Iterable[FileInfo],
    references: Iterable[FileInfo] = (),
    hasher: Callable[[Path], str] = sha256_file,
) -> DuplicateIndex:
    """Find candidates whose content equals another file's.

    Only files sharing their size are hashed. The original kept for each
    group is, in order of preference: a file already organized (reference),
    then the oldest file, then the shortest path. Empty files are ignored.

    Args:
        candidates: Files that may be moved.
        references: Files already organized (never reported as duplicates).
        hasher: Function returning a content digest.

    Returns:
        The duplicates and how many files were hashed.
    """
    by_size: dict[int, list[tuple[FileInfo, bool]]] = defaultdict(list)
    for item in candidates:
        if item.size > 0:
            by_size[item.size].append((item, False))
    for item in references:
        if item.size in by_size:
            by_size[item.size].append((item, True))

    originals: dict[PurePosixPath, PurePosixPath] = {}
    hashed = 0
    for group in by_size.values():
        if sum(1 for _, is_reference in group if not is_reference) == 0 or len(group) < 2:
            continue
        by_digest: dict[str, list[tuple[FileInfo, bool]]] = defaultdict(list)
        for item, is_reference in group:
            try:
                digest = hasher(item.path)
            except OSError:
                continue
            hashed += 1
            by_digest[digest].append((item, is_reference))
        for members in by_digest.values():
            if len(members) < 2:
                continue
            members.sort(
                key=lambda member: (
                    not member[1],
                    member[0].mtime,
                    len(member[0].relative.as_posix()),
                    member[0].relative.as_posix().casefold(),
                )
            )
            original = members[0][0]
            for item, is_reference in members[1:]:
                if not is_reference:
                    originals[item.relative] = original.relative
    return DuplicateIndex(originals=originals, hashed=hashed)


def build_plan(
    root: Path,
    rules: Rules,
    options: Options,
    scan_result: ScanResult | None = None,
    *,
    probe: OpenFileProbe | None = None,
) -> Plan:
    """Build the plan for ``root``.

    Args:
        root: Absolute, resolved target folder.
        rules: Effective rules.
        options: User options.
        scan_result: A previous scan to reuse (scans ``root`` when omitted).
        probe: Detector of in-use files, forwarded to the scanner.

    Returns:
        The plan; nothing is changed on disk.
    """
    if scan_result is None:
        scan_result = scan(
            root, rules, recursive=options.recursive, ignore=options.ignore, probe=probe
        )
    duplicates = find_duplicates(scan_result.candidates, scan_result.references)
    allocator = NameAllocator(root, (*rules.compound_extensions, *COMPOUND_EXTENSIONS))
    plan = Plan(root=root, rules=rules, options=options, skipped=list(scan_result.skipped))
    plan.hashed = duplicates.hashed

    for item in scan_result.candidates:
        original = duplicates.originals.get(item.relative)
        if original is not None and options.move_duplicates:
            folder_name = rules.duplicates_folder
            folder = PurePosixPath(folder_name)
            kind = ActionKind.DUPLICATE
        else:
            folder_name = rules.category_for(item.relative.name)
            folder = PurePosixPath(folder_name)
            if options.by_date:
                folder = folder / date_folder(item.mtime)
            kind = ActionKind.ORGANIZE
        destination, renamed = allocator.allocate(folder / item.relative.name)
        plan.actions.append(
            MoveAction(
                file=item,
                destination=destination,
                folder=folder_name,
                kind=kind,
                duplicate_of=original,
                renamed=renamed,
            )
        )
    return plan
