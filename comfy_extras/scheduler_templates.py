"""Prompt graph templates submitted to a node through V-Scheduler.

A template is plain ComfyUI prompt JSON with ``{{name}}`` placeholders that the
submitting node fills from its own widget values.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_PLACEHOLDER = re.compile(r"\{\{([A-Za-z0-9_.-]+)\}\}")


def graph_names(directory):
    return sorted(path.stem for path in Path(directory).glob("*.json"))


def load_graph(directory, name):
    if not NAME.fullmatch(name):
        raise ValueError(f"invalid workflow name {name!r}")
    return json.loads((Path(directory) / f"{name}.json").read_text())


def _placeholders(value):
    if isinstance(value, str):
        yield from _PLACEHOLDER.findall(value)
    elif isinstance(value, list):
        for item in value:
            yield from _placeholders(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _placeholders(item)


def _substitute(value, replacements):
    if isinstance(value, str):
        whole = _PLACEHOLDER.fullmatch(value)
        if whole and whole.group(1) in replacements:
            return replacements[whole.group(1)]
        return _PLACEHOLDER.sub(lambda match: str(replacements.get(match.group(1), match.group(0))), value)
    if isinstance(value, list):
        return [_substitute(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: _substitute(item, replacements) for key, item in value.items()}
    return value


def render_graph(template, params):
    if not isinstance(template, dict) or not template:
        raise ValueError("graph template must be a non-empty object")
    missing = sorted({name for name in _placeholders(template) if name not in params})
    if missing:
        raise ValueError("graph references unresolved inputs: " + ", ".join(missing))
    return _substitute(template, params)
