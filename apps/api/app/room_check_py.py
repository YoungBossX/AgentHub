"""Isolated -I -S worker. Parse and compile only, never import or run a candidate."""

import ast
import json
import sys


def expression(node, names, depth=0):
    if depth > 12:
        raise ValueError
    if isinstance(node, ast.Name) and node.id in names:
        return ["arg", names.index(node.id)]
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        return ["bool", node.value]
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


def shape(module, name):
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
    if len(names) != (1 if name == "query" else 2):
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
    failures, removed, forms = [], [], {}
    for name, content in payload["files"].items():
        try:
            module = ast.parse(content)
            compile(module, "<candidate>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError, OverflowError, RecursionError) as exc:
            failures.append(dict(file=name, line=getattr(exc, "lineno", 0) or 0, code="SyntaxError"))
            continue
        forms[name] = shape(module, {"src/query.py": "query", "src/results.py": "accepts"}.get(name))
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
