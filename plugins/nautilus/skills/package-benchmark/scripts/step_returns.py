#!/usr/bin/env python3
"""Print every `step` return that carries a reward.

A hit is a gym 4-tuple or gymnasium 5-tuple, whose second value is the reward, or any
return whose expression names `reward` as a variable or keyword, such as a Brax/MJX
`state.replace(..., reward=...)` or a dm_env `TimeStep(...)`. Reads the source, so it sees
the whole body of every `step`, however long. Each line is `<file>:<line>: return <expr>`.
Files that do not parse are named on stderr.

    step_returns.py <pkg>/
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path


def _names_reward(expr: ast.expr) -> bool:
    return any((isinstance(n, ast.Name) and n.id == "reward")
               or (isinstance(n, ast.keyword) and n.arg == "reward") for n in ast.walk(expr))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pkg", type=Path, help="the package directory to read")
    for path in sorted(parser.parse_args().pkg.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(errors="replace"), str(path))
        except SyntaxError as e:
            print(f"{path}: not parsed: {e.msg}", file=sys.stderr)
            continue
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name == "step":
                for node in ast.walk(fn):
                    if isinstance(node, ast.Return) and node.value is not None and (
                            (isinstance(node.value, ast.Tuple) and len(node.value.elts) in (4, 5))
                            or _names_reward(node.value)):
                        print(f"{path}:{node.lineno}: return {ast.unparse(node.value)}")


if __name__ == "__main__":
    main()
