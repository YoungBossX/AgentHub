"""Constant container entry points. The host never imports candidate modules."""

# Node isolates each file in a child process. Count only reported test results,
# not a successful process exit, an empty suite, or the file wrapper itself.
NODE = r"""
"use strict"
const {run} = require("node:test")
const fs = require("node:fs")
const files = JSON.parse(fs.readFileSync(0, "utf8")).map(name => "/work/" + name)
// Do not propagate this supervisor's -e program and stdin reader to children.
process.execArgv = ["--max-old-space-size=128"]
const tests = run({files, concurrency: 1, isolation: "process", execArgv: process.execArgv})
const seen = new Set()
let total = 0, failed = 0, skipped = 0, output = 0
tests.on("data", ({type, data}) => {
  if (type === "test:stdout" || type === "test:stderr") {
    output += Buffer.byteLength(data.message)
    if (output > 65536) process.exit(3)
  }
  if (type !== "test:pass" && type !== "test:fail") return
  if (data.details?.type !== "test" || files.includes(data.name)) {
    if (type === "test:fail" && data.details?.error?.failureType !== "subtestsFailed") process.exitCode = 2
    return
  }
  total++
  if (files.includes(data.file)) seen.add(data.file)
  if (data.skip || data.todo) skipped++
  else if (type === "test:fail") failed++
})
tests.on("error", () => {process.exitCode = 2})
tests.on("end", () => process.stdout.write(JSON.stringify({total, failed, skipped, files: seen.size})))
"""

PYTHON = r"""
import contextlib, importlib.util, json, os, sys, unittest
paths = json.load(sys.stdin)
summary = dict(total=0, failed=0, skipped=0, files=0)
sys.path.extend(["/work", "/work/src"])
with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
    for i, path in enumerate(paths):
        filename = "/work/" + path
        spec = importlib.util.spec_from_file_location("project_test_" + str(i), filename)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        suite = unittest.TestLoader().loadTestsFromModule(module)
        result = unittest.TestResult()
        count = suite.countTestCases()
        suite.run(result)
        if count and count == result.testsRun:
            summary["files"] += 1
        summary["total"] += result.testsRun
        summary["failed"] += len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses)
        summary["skipped"] += len(result.skipped) + len(result.expectedFailures)
print(json.dumps(summary))
"""

DRIVERS = {
    "frontend": ("/usr/local/bin/node", "--max-old-space-size=128", "-e", NODE),
    "backend": ("/usr/local/bin/python", "-I", "-S", "-B", "-c", PYTHON),
}
