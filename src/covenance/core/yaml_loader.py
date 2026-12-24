"""Safe YAML loading with source positions (VL-06, VL-07).

Loading never builds objects from tags and never imports or runs project code.
The text is composed into nodes first (this keeps line and column), checked for
unsupported tags, non-scalar keys and duplicate keys, and only then constructed
with ruamel.yaml's safe constructor.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import MarkedYAMLError, YAMLError
from ruamel.yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from covenance.core.located_error import ConfigError, LocatedError

PathKey = str | int
FieldPath = tuple[PathKey, ...]
Position = tuple[int, int]

_YAML_NS = "tag:yaml.org,2002:"
_ALLOWED_TAGS = frozenset(
    _YAML_NS + name
    for name in ("str", "int", "float", "bool", "null", "map", "seq", "merge", "timestamp")
)
_MERGE_TAG = _YAML_NS + "merge"  # what ruamel treats as a merge key, whatever its text
# ruamel flattens merge sources into one pair list before de-duplicating, so
# merges of merges can multiply. Cap the flattened pair count per mapping.
MAX_MERGED_PAIRS = 10_000


def format_field(path: FieldPath) -> str:
    """Render a path as `promises[1].kind`."""
    out = ""
    for part in path:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}" if out else part
    return out


@dataclass(frozen=True)
class LoadedYaml:
    """A parsed mapping plus where each entry came from.

    `positions` maps a field path to a 1-based (line, column).
    """

    file: str
    data: dict[str, Any]
    positions: Mapping[FieldPath, Position]

    def locate(self, path: FieldPath) -> Position | None:
        """Position of `path`, or of its nearest ancestor that has one."""
        for end in range(len(path), -1, -1):
            found = self.positions.get(path[:end])
            if found is not None:
                return found
        return None

    def error(self, path: FieldPath, message: str, fix: str = "") -> LocatedError:
        """Build a LocatedError for `path` in this file."""
        position = self.locate(path)
        line, column = position if position else (None, None)
        return LocatedError(
            file=self.file,
            message=message,
            line=line,
            column=column,
            field=format_field(path),
            fix=fix,
        )


def _position(node: Node) -> Position:
    return node.start_mark.line + 1, node.start_mark.column + 1


class _Walker:
    """Collects positions and problems from a composed node tree."""

    def __init__(self, file: str) -> None:
        self.file = file
        self.positions: dict[FieldPath, Position] = {}
        self.errors: list[LocatedError] = []
        # Aliases reuse one node object, so ids identify shared collections.
        self._active: set[int] = set()
        self._done: set[int] = set()
        # Flattened pair count per mapping node (own keys plus merged sources).
        self._pairs: dict[int, int] = {}

    def _problem(self, node: Node, path: FieldPath, message: str, fix: str = "") -> None:
        line, column = _position(node)
        self.errors.append(LocatedError(self.file, message, line, column, format_field(path), fix))

    def walk(self, node: Node, path: FieldPath, via_merge: bool = False) -> None:
        """Check `node` and its children.

        A list or mapping may be reached a second time only as a `<<` merge
        source. Any other alias to a collection is rejected: it can be
        self-referencing or expand exponentially (a "billion laughs" file).
        """
        tag = str(node.tag)
        if tag not in _ALLOWED_TAGS:
            self._problem(
                node,
                path,
                f"tag `{tag.removeprefix(_YAML_NS)}` is not allowed",
                "Remove the tag. Only plain YAML values are supported.",
            )
            return
        if not isinstance(node, MappingNode | SequenceNode):
            return
        node_id = id(node)
        if node_id in self._active:
            self._problem(
                node,
                path,
                "recursive alias is not allowed",
                "Remove the alias that refers back to its own parent.",
            )
            return
        if node_id in self._done:
            if not via_merge:
                self._problem(
                    node,
                    path,
                    "an alias to a list or mapping is only allowed as a `<<` merge source",
                    "Repeat the content instead of using `*alias`.",
                )
            return
        self._active.add(node_id)
        if isinstance(node, MappingNode):
            self._walk_mapping(node, path)
        else:
            for index, item in enumerate(node.value):
                self.positions.setdefault(path + (index,), _position(item))
                self.walk(item, path + (index,))
        self._active.discard(node_id)
        self._done.add(node_id)

    def _walk_mapping(self, node: MappingNode, path: FieldPath) -> None:
        seen: dict[str, int] = {}
        pairs = 0
        for key, value in node.value:
            if not isinstance(key, ScalarNode):
                self._problem(key, path, "mapping keys must be plain scalars")
                continue
            name = str(key.value)
            if key.tag == _MERGE_TAG:
                sources = value.value if isinstance(value, SequenceNode) else [value]
                for source in sources:
                    self.walk(source, path, via_merge=True)
                    pairs += self._pairs.get(id(source), 0)
                continue
            child = path + (name,)
            if name in seen:
                self._problem(
                    key,
                    child,
                    f"duplicate key `{name}` (first defined on line {seen[name]})",
                    "Remove or rename one of the duplicate keys.",
                )
                continue
            seen[name] = _position(key)[0]
            pairs += 1
            self.positions[child] = _position(key)
            self.walk(value, child)
        self._pairs[id(node)] = pairs
        if pairs > MAX_MERGED_PAIRS:
            self._problem(
                node,
                path,
                f"merges expand to {pairs} entries (limit {MAX_MERGED_PAIRS})",
                "Merge fewer or smaller mappings; nested `<<` merges multiply in size.",
            )


def _syntax_error(file: str, exc: MarkedYAMLError) -> LocatedError:
    mark = exc.problem_mark or exc.context_mark
    line, column = (mark.line + 1, mark.column + 1) if mark else (None, None)
    return LocatedError(
        file=file,
        message=f"invalid YAML: {exc.problem or exc.context or 'syntax error'}",
        line=line,
        column=column,
        fix="Fix the YAML syntax at this position (check indentation, colons and quotes).",
    )


def load_yaml_text(text: str, file: str) -> LoadedYaml:
    """Parse `text` safely. Raises ConfigError with every problem found."""
    try:
        return _load(text, file)
    except RecursionError as exc:
        raise ConfigError(
            [
                LocatedError(
                    file,
                    "YAML is nested too deeply",
                    fix="Flatten the structure or split it across files.",
                )
            ]
        ) from exc


def _load(text: str, file: str) -> LoadedYaml:
    yaml = YAML(typ="safe")
    try:
        root = yaml.compose(text)
    except MarkedYAMLError as exc:
        raise ConfigError([_syntax_error(file, exc)]) from exc
    except YAMLError as exc:
        raise ConfigError([LocatedError(file, f"invalid YAML: {exc}")]) from exc

    if root is None:
        raise ConfigError(
            [LocatedError(file, "file is empty", fix="Add `version: 1` and the file's content.")]
        )
    if not isinstance(root, MappingNode):
        line, column = _position(root)
        raise ConfigError(
            [
                LocatedError(
                    file,
                    "top level must be a mapping of keys to values",
                    line,
                    column,
                    fix="Start the file with `version: 1` followed by other keys.",
                )
            ]
        )

    walker = _Walker(file)
    walker.positions[()] = _position(root)
    walker.walk(root, ())
    if walker.errors:
        raise ConfigError(walker.errors)

    try:
        data = yaml.load(text)
    except YAMLError as exc:
        raise ConfigError([LocatedError(file, f"invalid YAML: {exc}")]) from exc
    return LoadedYaml(file=file, data=data, positions=walker.positions)


def load_yaml_file(path: Path, display_name: str | None = None) -> LoadedYaml:
    """Read and parse a file. Unreadable or non-UTF-8 files raise ConfigError."""
    name = display_name or path.as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(
            [LocatedError(name, "file not found", fix="Create it or run `vow init`.")]
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(
            [LocatedError(name, f"cannot read file: {exc}", fix="Check the file is UTF-8 text.")]
        ) from exc
    return load_yaml_text(text, name)
