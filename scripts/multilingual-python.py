"""Standard-library driver. Host caller supplies pinned controls only, never a candidate patch."""
from hashlib import sha256
import json
import sys
import types


class Key:
    def __bool__(self):
        return False

    def __call__(self, x):
        return x % 2


def probe(name, m, x):
    if name == "p01":
        values, size = x
        return list(m.replace(values, lambda *items: items == (1, 2), [9], window_size=size))
    if name == "p02":
        return m.all_unique(x[0], key=None if x[1] == "none" else Key())
    if name == "p03":
        return list(m.constrained_batches(["a", "bb", "cc"], 3, max_count=x))
    if name == "p04":
        values, size, mode = x
        it = m.seekable(values, maxlen=size)
        view = it.peek if mode == "peek" else lambda: bool(it)
        return [view(), view(), list(it)]
    if name == "p05":
        return list(m.interleave_evenly(x[0], lengths=x[1]))
    if name == "p06":
        op, e, delta = x
        a, b = m.numeric_range(10**e), m.numeric_range(10**e+delta)
        return a == b if op == "eq" else hash(a) == hash(b)
    if name == "p07":
        return list(m.iter_splitlines(x))
    if name == "p08":
        return m.split(x[0], sep=0, maxsplit=x[1])
    if name == "p09":
        return m.bytes2human(*x)
    if name == "p10":
        return m.Bits(*x).as_int()
    raise RuntimeError("Unknown probe")


def evaluate(job):
    name = job["id"]
    package = "more_itertools" if name <= "p06" else "boltons"
    parent = sys.modules[package] = types.ModuleType(package)
    parent.__path__ = []
    modules = ["recipes", "more"] if package == "more_itertools" else [
        {"p07": "strutils", "p08": "iterutils", "p09": "strutils", "p10": "mathutils"}[name]]
    for module in modules:
        key = package+"."+module
        path = package+"/"+module+".py"
        m = sys.modules[key] = types.ModuleType(key)
        m.__package__ = package
        m.__file__ = path
        setattr(parent, module, m)
        exec(compile(job["files"][path], path, "exec"), vars(m))
    results = []
    for x in job["inputs"]:
        try:
            results.append({"value": probe(name, m, x)})
        except ValueError:
            results.append({"value": "ValueError"})
        except Exception as error:
            results.append({"error": type(error).__name__})
    return results


if __name__ == "__main__":
    jobs = json.load(sys.stdin)
    fingerprint = sha256(json.dumps(jobs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if fingerprint != "4092c3a0d9c3746b2b40660121ac2d130e8987a4259bfeddda5efd0e07c27cc9":
        raise SystemExit("Host execution is restricted to the frozen Python controls")
    print(json.dumps([evaluate(job) for job in jobs]))
