"""Isolated -I -S worker. Parse and compile only, never import or run a candidate."""

import ast
from collections import defaultdict
import json
import sys


def dependency_index(files):
    """Resolve imports against the approved inventory only, never sys.path."""
    names = list(files)
    positions = {path: i for i, path in enumerate(names)}
    modules = defaultdict(set)
    for idx, path in enumerate(names):
        parts = path[:-3].removesuffix("/__init__").split("/")
        for start in range(len(parts)):
            modules[tuple(parts[start:])].add(idx)
    edges, incomplete = [], set()
    dynamic = False
    for idx, (path, source) in enumerate(files.items()):
        refs = set()
        parent = tuple(path.split("/")[:-1])

        def resolve(parts, *, required=True, relative=False):
            candidates = modules.get(parts, set())
            if relative:
                stem = "/".join(parts)
                candidates = {i for i in candidates if names[i] in (stem + ".py", stem + "/__init__.py")}
            if len(candidates) > 1 or (not candidates and required and
                                       (relative or parts[0] not in sys.stdlib_module_names)):
                incomplete.add(idx)
            for i in candidates:
                refs.add(i)
                # Importing pkg.child also imports its package initializers.
                pieces = names[i].split("/")
                for end in range(1, len(pieces)):
                    init = "/".join(pieces[:end]) + "/__init__.py"
                    if init in positions:
                        refs.add(positions[init])

        try:
            module = ast.parse(source)
        except (SyntaxError, ValueError, OverflowError, RecursionError):
            edges.append([])
            incomplete.add(idx)
            continue
        for node in ast.walk(module):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    resolve(tuple(alias.name.split(".")))
            elif isinstance(node, ast.ImportFrom):
                if node.level > len(parent):
                    incomplete.add(idx)
                    continue
                base = parent[:len(parent) - node.level + 1] if node.level else ()
                if node.module:
                    base += tuple(node.module.split("."))
                resolve(base, relative=bool(node.level), required=bool(node.module))
                for alias in node.names:
                    if alias.name != "*":
                        resolve((*base, alias.name), relative=bool(node.level), required=not node.module)
            elif isinstance(node, ast.Call) and (
                getattr(node.func, "id", "") in {"__import__", "import_module"}
                or getattr(node.func, "attr", "") == "import_module"
            ):
                dynamic = True
                incomplete.add(idx)
            if len(refs) > 256:
                raise ValueError("Dependency index budget exceeded")
        edges.append(sorted(refs - {idx}))
    return dict(edges=edges, incomplete=sorted(incomplete), dynamic=dynamic)


def expression(node, names, depth=0):
    if depth > 12:
        raise ValueError
    if isinstance(node, ast.Name) and node.id in names:
        return ["arg", names.index(node.id)]
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        return ["bool", node.value]
    if isinstance(node, ast.Constant) and type(node.value) is int and abs(node.value) < 2**53:
        return ["int", node.value]
    if (
        isinstance(node, ast.Call)
        and not node.args
        and not node.keywords
        and isinstance(node.func, ast.Attribute)
    ):
        op = {
            "strip": "trim",
            "lstrip": "trimStart",
            "rstrip": "trimEnd",
            "upper": "toUpperCase",
            "lower": "toLowerCase",
        }[node.func.attr]
        return [op, expression(node.func.value, names, depth + 1)]
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        op = {ast.Eq: "===", ast.NotEq: "!==", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
        return [
            op[type(node.ops[0])],
            expression(node.left, names, depth + 1),
            expression(node.comparators[0], names, depth + 1),
        ]
    raise ValueError


def shape(module, name, arity):
    if not name or len(module.body) != 1:
        return None
    fn = module.body[0]
    if (
        not isinstance(fn, ast.FunctionDef)
        or fn.name != name
        or fn.decorator_list
        or len(fn.body) != 1
        or not isinstance(fn.body[0], ast.Return)
        or fn.args.kwonlyargs
        or fn.args.posonlyargs
        or fn.args.vararg
        or fn.args.kwarg
        or fn.args.defaults
        or fn.args.kw_defaults
        or fn.returns
        or getattr(fn, "type_params", None)
        or any(a.annotation for a in fn.args.args)
    ):
        return None
    names = [arg.arg for arg in fn.args.args]
    if len(names) != arity or len(set(names)) != len(names):
        return None
    try:
        return expression(fn.body[0].value, names)
    except (KeyError, ValueError):
        return None


def exports(module):
    return {
        n.name
        for n in module.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.name.startswith("_")
    }


def main(payload):
    if payload.get("index"):
        return dependency_index(payload["files"])
    failures, removed, forms = [], [], {}
    for name, content in payload["files"].items():
        try:
            module = ast.parse(content)
            compile(module, "<candidate>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError, OverflowError, RecursionError) as exc:
            failures.append(dict(file=name, line=getattr(exc, "lineno", 0) or 0, code="SyntaxError"))
            continue
        if name in payload["targets"]:
            forms[name] = shape(module, *payload["targets"][name])
        if name in payload["before"]:
            try:
                if exports(ast.parse(payload["before"][name])) - exports(module):
                    removed.append(name)
            except (SyntaxError, ValueError, OverflowError, RecursionError):
                pass
    return dict(
        compiler="Python " + sys.version.split()[0], compile=failures[:12], forms=forms, removed=removed
    )


if __name__ == "__main__":
    print(json.dumps(main(json.loads(sys.stdin.buffer.read()))))
