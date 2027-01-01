#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-3.0-only
"""Repository scan for the milestone bug/regression gate.

Checks Python sources for: SQL built by string formatting instead of bound parameters, print() calls outside
tests, eval/exec, leftover TODO/FIXME/XXX/HACK markers, and literal credential assignments in tracked text files.
Exit code 0 means clean, 1 means findings printed on stdout.
"""

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "odoo_financial_reports"
SKIP_DIRS = {".git", "__pycache__", ".ruff_cache", "node_modules"}
CREDENTIAL_RE = re.compile(r"(password|secret|api_key|token)\s*=\s*['\"][A-Za-z0-9_-]{12,}['\"]", re.I)
TEXT_SUFFIXES = {".py", ".xml", ".csv", ".md", ".json", ".yml", ".yaml"}


def scan_python(path):
    failures = []
    text = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text, str(path))
    except SyntaxError as exc:
        return [f"{path}:{exc.lineno}: syntax error: {exc.msg}"]
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "execute" and node.args:
            first = node.args[0]
            built = (
                isinstance(first, ast.JoinedStr)
                or (isinstance(first, ast.BinOp) and isinstance(first.op, ast.Mod))
                or (
                    isinstance(first, ast.Call)
                    and isinstance(first.func, ast.Attribute)
                    and first.func.attr == "format"
                )
            )
            if built:
                failures.append(f"{path}:{node.lineno}: cr.execute with built SQL (bind parameters)")
        name = getattr(func, "id", getattr(func, "attr", ""))
        if name == "print" and "tests" not in path.parts and path.name != "scan.py":
            failures.append(f"{path}:{node.lineno}: print() call")
        if name in ("eval", "exec", "__import__"):
            failures.append(f"{path}:{node.lineno}: {name}() call")
    for lineno, line in enumerate(text.splitlines(), 1):
        for marker in ("TODO", "FIXME", "XXX", "HACK"):
            if marker in line:
                failures.append(f"{path}:{lineno}: {marker} marker")
    return failures


def main():
    failures = []
    py_files = sorted(p for p in MODULE.rglob("*.py") if "__pycache__" not in p.parts)
    for path in py_files:
        failures.extend(scan_python(path))
    scanned = 0
    for path in sorted(ROOT.rglob("*")):
        if path.is_dir() or any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix not in TEXT_SUFFIXES or path.name == "scan.py":
            continue
        scanned += 1
        text = path.read_text(encoding="utf-8", errors="ignore")
        if CREDENTIAL_RE.search(text) and "test" not in path.name.lower():
            failures.append(f"{path}: possible embedded credential")
    print(f"scanned {len(py_files)} python files and {scanned} text files")
    if failures:
        print("\n".join(failures))
        return 1
    print("scan clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
