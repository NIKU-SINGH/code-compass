"""Scope helpers for the resolver's same-file rule (rule 3b in ``phases/resolution.py``).

A bare call such as ``helper()`` that is not imported refers to the ``helper``
defined at the top level of the caller's own file, unless the caller binds
``helper`` itself (a parameter, a local variable, a nested ``def``). These two
helpers answer both halves: what the caller binds, and what the file defines.

Example:
    In ``a.py``::

        def helper(): ...
        def run(): helper()             # -> a.py's helper
        def apply(helper): helper()     # -> the parameter, not a.py's helper

    ``local_names`` of ``apply``'s source holds ``helper``, so the resolver skips the
    file lookup for it; for ``run`` it does not, and ``top_level_target("helper", ...)``
    returns the id of ``a.py``'s ``helper``.
"""

from __future__ import annotations

import ast
import textwrap
from functools import lru_cache

from compass_core.ir.models import ParsedFile
from compass_core.shared_types import SymbolKind

LOCAL_NAMES_CACHE_SIZE = 4096
"""How many callers' local-name sets ``local_names`` keeps, so each is parsed once."""

NEW_SCOPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Lambda,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)
"""Nodes whose bodies are their own scope: bindings inside them are not the caller's."""

TOP_LEVEL_KINDS = (SymbolKind.CLASS, SymbolKind.FUNCTION)
"""Kinds a bare same-file call can name; a method needs its class (``Worker.run``)."""


@lru_cache(maxsize=LOCAL_NAMES_CACHE_SIZE)
def local_names(source: str) -> frozenset[str]:
    """Names a function binds in its own scope, which shadow the module's names.

    Python treats a name as local to a function when the function binds it anywhere:
    as a parameter, an assignment or loop target, an import, an ``except ... as``, or
    a nested ``def``/``class``. Names declared ``global`` or ``nonlocal`` are not
    local. Bindings inside nested functions, classes, lambdas and comprehensions
    belong to those scopes and are skipped.

    Args:
        source: The function's source text, as ``Definition.source`` holds it
            (indented for a method; decorators included).

    Returns:
        The local names, or an empty set when *source* is not one parsable function.

    Example:
        >>> sorted(local_names("def outer(helper):\\n    def run(): pass\\n    x = 1\\n"))
        ['helper', 'run', 'x']
    """
    try:
        tree = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return frozenset()
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef | ast.AsyncFunctionDef):
        return frozenset()
    func = tree.body[0]
    args = func.args
    params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    params += [p for p in (args.vararg, args.kwarg) if p is not None]
    names = {p.arg for p in params}
    declared: set[str] = set()
    pending: list[ast.AST] = list(func.body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
            names.add(node.id)
        elif isinstance(node, ast.Global | ast.Nonlocal):
            declared.update(node.names)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            names.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.ExceptHandler) and node.name is not None:
            names.add(node.name)  # an ``except E:`` without ``as`` binds nothing
        if not isinstance(node, NEW_SCOPES):
            pending.extend(ast.iter_child_nodes(node))
    return frozenset(names - declared)


def top_level_target(name: str, file: ParsedFile, symbol_table: dict[str, str]) -> str | None:
    """Resolve *name* against the top-level classes and functions of *file*.

    The first segment must be defined at module level (no ``parent_id``): a bare
    ``run()`` means the module's ``run``, never a method named ``run`` on some class
    in the file. Each further segment is a method of the previous one. When the file
    defines the name twice, the last definition wins, as it does when Python runs it.

    Args:
        name: The raw call, bare (``helper``) or dotted (``Worker.run``).
        file: The caller's own file.
        symbol_table: Global known-id set (Definition.id -> Definition.id).

    Returns:
        The callee's Definition id, or None when the file has no such top-level name
        (or the dotted remainder is not a method of it).

    Example:
        In ``a.py`` holding ``def helper(): ...`` and ``def run(): helper()``,
        ``top_level_target("helper", a_py, table)`` returns ``"py::a::helper"``.
    """
    head, *rest = name.split(".")
    candidates = [
        d
        for d in file.definitions
        if d.name == head and d.parent_id is None and d.kind in TOP_LEVEL_KINDS
    ]
    if not candidates:
        return None
    current = candidates[-1]
    for part in rest:
        child = next(
            (
                d
                for d in file.definitions
                if d.name == part and d.parent_id == current.id and d.kind == SymbolKind.METHOD
            ),
            None,
        )
        if child is None:
            return None
        current = child
    return symbol_table.get(current.id)
