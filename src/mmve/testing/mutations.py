"""JSON Pointer mutation applier (add, remove, replace) for MIR documents."""

from __future__ import annotations

import copy
from typing import Any


def _decode_token(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def apply_json_patch(doc: dict[str, Any], operations: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a deep copy of doc with RFC 6902-style add/remove/replace operations applied."""
    mutated = copy.deepcopy(doc)
    for op_spec in operations:
        op = op_spec["op"]
        path = op_spec["path"]
        if not path.startswith("/"):
            raise ValueError(f"Mutation path must start with '/': {path!r}")
        tokens = [_decode_token(t) for t in path.split("/")[1:]]
        if not tokens:
            raise ValueError("Mutation path cannot target document root")

        parent: Any = mutated
        for tok in tokens[:-1]:
            if isinstance(parent, list):
                parent = parent[int(tok)]
            elif isinstance(parent, dict):
                parent = parent[tok]
            else:
                raise ValueError(f"Cannot traverse token {tok!r} in non-container {type(parent)}")

        leaf = tokens[-1]
        if op == "add":
            val = copy.deepcopy(op_spec["value"])
            if isinstance(parent, list):
                if leaf == "-":
                    parent.append(val)
                else:
                    parent.insert(int(leaf), val)
            elif isinstance(parent, dict):
                parent[leaf] = val
            else:
                raise ValueError(f"Cannot add at {path!r}")
        elif op == "replace":
            val = copy.deepcopy(op_spec["value"])
            if isinstance(parent, list):
                parent[int(leaf)] = val
            elif isinstance(parent, dict):
                if leaf not in parent:
                    raise KeyError(f"Replace target {path!r} does not exist")
                parent[leaf] = val
            else:
                raise ValueError(f"Cannot replace at {path!r}")
        elif op == "remove":
            if isinstance(parent, list):
                parent.pop(int(leaf))
            elif isinstance(parent, dict):
                del parent[leaf]
            else:
                raise ValueError(f"Cannot remove at {path!r}")
        else:
            raise ValueError(f"Unsupported mutation op: {op!r}")

    return mutated
