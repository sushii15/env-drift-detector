#!/usr/bin/env python3
"""
env-drift-detector: Finds drift between your .env.example and actual env var usage in code.
"""

import ast
import re
import sys
import os
import argparse
import json
from pathlib import Path
from typing import Set, Dict, List, Optional
from dataclasses import dataclass, field


@dataclass
class EnvUsage:
    var_name: str
    file: str
    line: int
    method: str


@dataclass
class DriftReport:
    example_vars: Set[str] = field(default_factory=set)
    code_vars: Dict[str, List[EnvUsage]] = field(default_factory=dict)
    undocumented: Set[str] = field(default_factory=set)
    dead_config: Set[str] = field(default_factory=set)
    well_documented: Set[str] = field(default_factory=set)


class PythonEnvVisitor(ast.NodeVisitor):
    def __init__(self, filepath: str):
        self.filepath = filepath
        self.usages: List[EnvUsage] = []

    def visit_Call(self, node: ast.Call):
        # os.getenv('VAR')
        if (isinstance(node.func, ast.Attribute) and node.func.attr == "getenv" and node.args):
            key = self._str(node.args[0])
            if key:
                self.usages.append(EnvUsage(key, self.filepath, node.lineno, "os.getenv"))
        # os.environ.get('VAR')
        elif (isinstance(node.func, ast.Attribute) and node.func.attr == "get"
              and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "environ"
              and node.args):
            key = self._str(node.args[0])
            if key:
                self.usages.append(EnvUsage(key, self.filepath, node.lineno, "os.environ.get"))
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript):
        # os.environ['VAR']
        if isinstance(node.value, ast.Attribute) and node.value.attr == "environ":
            key = self._str(node.slice)
            if key:
                self.usages.append(EnvUsage(key, self.filepath, node.lineno, "os.environ[key]"))
        self.generic_visit(node)

    @staticmethod
    def _str(node) -> Optional[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        return None


def scan_python_file(filepath: str) -> List[EnvUsage]:
    try:
        source = Path(filepath).read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=filepath)
        visitor = PythonEnvVisitor(filepath)
        visitor.visit(tree)
        return visitor.usages
    except SyntaxError:
        return []


_JS_ENV_RE = re.compile(r'process\.env\.([A-Z][A-Z0-9_]*)')
_JS_ENV_BRACKET_RE = re.compile(r"process\.env\[['\"]([\w]+)['\"]\]")
_PY_GETENV_RE = re.compile(r'''(?:os\.getenv|os\.environ\.get)\(\s*['"]([A-Z_][A-Z0-9_]*)['"]''')


def scan_js_file(filepath: str) -> List[EnvUsage]:
    usages = []
    try:
        lines = Path(filepath).read_text(encoding="utf-8", errors="replace").splitlines()
        for lineno, line in enumerate(lines, 1):
            for m in _JS_ENV_RE.finditer(line):
                usages.append(EnvUsage(m.group(1), filepath, lineno, "process.env.KEY"))
            for m in _JS_ENV_BRACKET_RE.finditer(line):
                usages.append(EnvUsage(m.group(1), filepath, lineno, "process.env[key]"))
    except Exception:
        pass
    return usages


_ENV_LINE_RE = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)\s*=')


def parse_env_example(filepath: str) -> Set[str]:
    vars_ = set()
    try:
        for line in Path(filepath).read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("#") or not line:
                continue
            m = _ENV_LINE_RE.match(line)
            if m:
                vars_.add(m.group(1))
    except FileNotFoundError:
        pass
    return vars_


ENV_EXAMPLE_NAMES = {".env.example", ".env.sample", ".env.template", ".env.defaults", ".env.dist"}
PYTHON_EXTS = {".py"}
JS_EXTS = {".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs"}
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build", ".tox"}


def find_env_examples(root: Path) -> List[Path]:
    return [root / name for name in ENV_EXAMPLE_NAMES if (root / name).exists()]


def scan_directory(root: Path, env_example_paths: Optional[List[Path]] = None) -> DriftReport:
    report = DriftReport()
    if env_example_paths is None:
        env_example_paths = find_env_examples(root)
    for ep in env_example_paths:
        report.example_vars |= parse_env_example(str(ep))

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fname in filenames:
            fpath = Path(dirpath) / fname
            suffix = fpath.suffix.lower()
            usages: List[EnvUsage] = []
            if suffix in PYTHON_EXTS:
                usages = scan_python_file(str(fpath))
                existing = {(u.var_name, u.line) for u in usages}
                try:
                    lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
                    for lineno, line in enumerate(lines, 1):
                        for m in _PY_GETENV_RE.finditer(line):
                            if (m.group(1), lineno) not in existing:
                                usages.append(EnvUsage(m.group(1), str(fpath), lineno, "regex_fallback"))
                except Exception:
                    pass
            elif suffix in JS_EXTS:
                usages = scan_js_file(str(fpath))
            for usage in usages:
                report.code_vars.setdefault(usage.var_name, []).append(usage)

    code_keys = set(report.code_vars.keys())
    report.undocumented = code_keys - report.example_vars
    report.dead_config = report.example_vars - code_keys
    report.well_documented = code_keys & report.example_vars
    return report


def format_report(report: DriftReport, root: Path, use_color: bool = True, verbose: bool = False) -> str:
    R = "\033[91m" if use_color else ""
    Y = "\033[93m" if use_color else ""
    G = "\033[92m" if use_color else ""
    B = "\033[1m" if use_color else ""
    D = "\033[2m" if use_color else ""
    X = "\033[0m" if use_color else ""

    lines = [
        "",
        f"{B}╔══════════════════════════════════════╗{X}",
        f"{B}║      env-drift-detector  report      ║{X}",
        f"{B}╚══════════════════════════════════════╝{X}",
        f"  Root: {root}",
        f"  Env example vars : {len(report.example_vars)}",
        f"  Code-referenced  : {len(report.code_vars)}",
        "",
    ]

    if report.undocumented:
        lines.append(f"{R}{B}UNDOCUMENTED ({len(report.undocumented)}) — used in code but missing from .env.example:{X}")
        for var in sorted(report.undocumented):
            lines.append(f"{R}    x {var}{X}")
            if verbose:
                for u in report.code_vars[var][:3]:
                    try:
                        rel = Path(u.file).relative_to(root)
                    except ValueError:
                        rel = u.file
                    lines.append(f"{D}        -> {rel}:{u.line}  [{u.method}]{X}")
    else:
        lines.append(f"{G}No undocumented env vars found!{X}")

    lines.append("")

    if report.dead_config:
        lines.append(f"{Y}{B}DEAD CONFIG ({len(report.dead_config)}) — in .env.example but never used in code:{X}")
        for var in sorted(report.dead_config):
            lines.append(f"{Y}    ~ {var}{X}")
    else:
        lines.append(f"{G}No dead config entries!{X}")

    lines.append("")

    if report.well_documented:
        lines.append(f"{G}DOCUMENTED ({len(report.well_documented)}) — in both code and .env.example:{X}")
        if verbose:
            for var in sorted(report.well_documented):
                lines.append(f"{G}    v {var}{X}")

    lines.append("")
    total = len(report.undocumented) + len(report.dead_config)
    if total == 0:
        lines.append(f"{G}{B}Perfect! No drift detected.{X}")
    else:
        c = R if report.undocumented else Y
        lines.append(f"{c}Drift score: {total} issue(s) found.{X}")
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="env-drift-detector",
        description="Detect drift between .env.example and actual env var usage in your codebase."
    )
    parser.add_argument("path", nargs="?", default=".", help="Root directory to scan")
    parser.add_argument("--env-file", action="append", dest="env_files", metavar="FILE")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--no-color", action="store_true")
    parser.add_argument("--fail-on-drift", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.path).resolve()
    if not root.is_dir():
        print(f"Error: '{root}' is not a directory.", file=sys.stderr)
        sys.exit(2)

    env_files = [Path(f) for f in args.env_files] if args.env_files else None
    report = scan_directory(root, env_files)
    use_color = not args.no_color and sys.stdout.isatty()

    if args.json:
        print(json.dumps({
            "example_vars": sorted(report.example_vars),
            "undocumented": sorted(report.undocumented),
            "dead_config": sorted(report.dead_config),
            "well_documented": sorted(report.well_documented),
        }, indent=2))
    else:
        print(format_report(report, root, use_color=use_color, verbose=args.verbose))

    if args.fail_on_drift and (report.undocumented or report.dead_config):
        sys.exit(1)


if __name__ == "__main__":
    main()
