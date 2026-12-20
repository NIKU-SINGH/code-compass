"""Score compass's call graph on PyCG's micro-benchmark, with PyCG's own scorer.

The benchmark and its scorer belong to PyCG (https://github.com/vitsalis/PyCG,
Apache-2.0): about 700 small programs, each with the call graph Python produces when
it runs. Nothing here decides what counts as right. ``adapt`` runs compass's pipeline
up to resolution on every case and only renames ids into PyCG's format
(``py::main::A.f`` becomes ``main.A.f``); ``score`` hands those files to PyCG's
``evaluation/common/score.py`` and prints its totals as a Markdown table.

The two steps run on different Pythons: ``adapt`` in the workspace, ``score`` on the
Python PyCG's scorer is written for (3.14), with no project installed.

Example:
    Clone PyCG at the commit CI uses, then run both steps::

        git clone https://github.com/vitsalis/PyCG.git .bench/PyCG
        git -C .bench/PyCG checkout a159b6d8ee83542bef260c18472f47ff386268e4
        uv run python scripts/bench_pycg.py adapt .bench/PyCG .bench/pycg-out
        uv run --no-project --python 3.14 python scripts/bench_pycg.py score \\
            .bench/PyCG .bench/pycg-out
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

SNIPPETS = Path("evaluation/micro-benchmark/snippets")
"""Where the cases live inside a PyCG checkout."""

SCORER = Path("evaluation/common/score.py")
"""PyCG's scorer inside a PyCG checkout."""

COMPASS_PREFIX = "py::"
"""Prefix of compass's module-qualified definition ids."""

BUILTINS_LIBRARY = "builtins"
"""The library name compass gives to bare builtins such as ``print``."""

PYCG_BUILTIN = "<builtin>."
"""PyCG's prefix for builtins."""

SKIP_CLASS_KIND = "class"
"""Definition kind PyCG does not list as a caller node."""

EDGE_SETS = ("inside", "outside", "all")
"""PyCG's edge sets: calls within the program, to builtins and the stdlib, and both."""


def module_of(path: str) -> str:
    """Turn a repo-relative file path into a dotted module name.

    Args:
        path: A path such as ``pkg/mod.py`` or ``pkg/__init__.py``.

    Returns:
        The module name, e.g. ``pkg.mod`` or ``pkg``.

    Example:
        >>> module_of("pkg/__init__.py")
        'pkg'
    """
    parts = path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def pycg_name(compass_id: str) -> str:
    """Rename a compass definition id to PyCG's dotted name.

    Args:
        compass_id: ``py::<module>::<Qualified.name>``, or ``<path>::<name>``.

    Returns:
        ``<module>.<Qualified.name>``, or the module alone for a module id.

    Example:
        >>> pycg_name("py::main::A.f")
        'main.A.f'
    """
    if compass_id.startswith(COMPASS_PREFIX):
        _, module, qualified = compass_id.split("::", 2)
    else:
        path, _, qualified = compass_id.partition("::")
        module = module_of(path)
    return f"{module}.{qualified}" if qualified else module


def external_name(full_ref: str, library: str) -> str:
    """Rename a call outside the program the way PyCG writes it.

    Args:
        full_ref: The callee as compass recorded it, e.g. ``print`` or ``os.path.join``.
        library: The library compass attributed it to.

    Returns:
        ``<builtin>.print`` for a bare builtin, otherwise ``full_ref`` unchanged.

    Example:
        >>> external_name("print", "builtins")
        '<builtin>.print'
    """
    bare_builtin = library == BUILTINS_LIBRARY and "." not in full_ref
    return f"{PYCG_BUILTIN}{full_ref}" if bare_builtin else full_ref


def call_graph(case: Path) -> dict[str, list[str]]:
    """Run compass up to resolution on one case and return its call graph.

    Nothing is written to a database: the pipeline stops after validation.

    Args:
        case: A case directory holding the program's ``.py`` files.

    Returns:
        PyCG's format: every function and module name mapped to the sorted names it calls.
    """
    from compass_core.phases.pipeline import Pipeline

    ctx = Pipeline(max_workers=1).run(case, case / ".unused.db", stop_after="validation")
    graph: dict[str, set[str]] = {}
    for parsed in ctx.parsed_files or []:
        graph.setdefault(parsed.module_name, set())
        for definition in parsed.definitions:
            if str(definition.kind) != SKIP_CLASS_KIND:
                graph.setdefault(pycg_name(definition.id), set())
    resolved = ctx.resolved_graph
    if resolved is not None:
        for edge in resolved.call_edges:
            graph.setdefault(pycg_name(edge.caller_id), set()).add(pycg_name(edge.callee_id))
        for ext in resolved.external_call_edges:
            graph.setdefault(pycg_name(ext.caller_id), set()).add(
                external_name(ext.full_ref, ext.library)
            )
    return {node: sorted(callees) for node, callees in sorted(graph.items())}


def adapt(pycg: Path, out: Path) -> int:
    """Write compass's graph for every case as ``out/micro/<category>/<case>.json``.

    Args:
        pycg: A PyCG checkout.
        out: The output directory; PyCG's scorer reads it as a tool directory.

    Returns:
        The number of cases on which compass crashed (each is scored as "no graph").
    """
    crashed = 0
    cases = sorted(p for p in (pycg / SNIPPETS).glob("*/*") if p.is_dir())
    for case in cases:
        target = out / "micro" / case.parent.name / f"{case.name}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.write_text(json.dumps(call_graph(case), indent=1))
        except Exception as exc:  # noqa: BLE001 - a crash is a result to report, not to hide
            crashed += 1
            print(f"crashed: {case.parent.name}/{case.name}: {exc!r}", file=sys.stderr)
    print(f"{len(cases)} cases, {crashed} crashed", file=sys.stderr)
    return crashed


def _load_scorer(pycg: Path) -> ModuleType:
    """Import PyCG's ``score.py`` from a checkout.

    Args:
        pycg: A PyCG checkout.

    Returns:
        The loaded scorer module.

    Raises:
        FileNotFoundError: If the checkout has no scorer at the expected path.
    """
    path = pycg / SCORER
    spec = importlib.util.spec_from_file_location("pycg_score", path)
    if spec is None or spec.loader is None:
        raise FileNotFoundError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ratio(part: int, whole: int) -> str:
    """Format a ratio to three places, or ``-`` when the whole is zero."""
    return f"{part / whole:.3f}" if whole else "-"


def score(pycg: Path, out: Path) -> str:
    """Score ``out`` with PyCG's scorer (raw mode) and render a Markdown table.

    Args:
        pycg: A PyCG checkout.
        out: The directory ``adapt`` wrote.

    Returns:
        A Markdown report: totals per edge set, then recall per category.
    """
    scorer = _load_scorer(pycg)
    categories = scorer.micro_categories(scorer.score_micro(out, pycg / SNIPPETS), "raw")
    total = scorer.micro_total(categories)
    lines = [
        "### PyCG micro-benchmark (scored by PyCG's own `score.py`, raw mode)",
        "",
        f"{total['cases']} cases, {total['failed']} failed, {total['exact']} exactly right.",
        "",
        "| Edges | Precision | Recall | TP | FP | FN |",
        "|---|---|---|---|---|---|",
    ]
    for edge_set in EDGE_SETS:
        c = total["counts"][edge_set]
        lines.append(
            f"| {edge_set} | {_ratio(c.tp, c.tp + c.fp)} | {_ratio(c.tp, c.tp + c.fn)} "
            f"| {c.tp} | {c.fp} | {c.fn} |"
        )
    lines += ["", "| Category | Cases | Exact | Inside recall |", "|---|---|---|---|"]
    for name, row in categories.items():
        c = row["counts"]["inside"]
        lines.append(f"| {name} | {row['cases']} | {row['exact']} | {_ratio(c.tp, c.tp + c.fn)} |")
    return "\n".join(lines)


def main() -> int:
    """Parse the command line and run ``adapt`` or ``score``.

    Returns:
        The process exit code: 1 if ``adapt`` saw a crash, else 0.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("adapt", "score"))
    parser.add_argument("pycg", type=Path, help="a PyCG checkout")
    parser.add_argument("out", type=Path, help="directory for compass's call graphs")
    args = parser.parse_args()
    if args.step == "adapt":
        return 1 if adapt(args.pycg, args.out) else 0
    print(score(args.pycg, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
