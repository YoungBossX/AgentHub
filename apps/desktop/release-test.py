"""Offline release policy tests: no installed frontend or Python dependencies needed."""
import unittest
from pathlib import Path
import importlib.util
from tempfile import TemporaryDirectory

spec = importlib.util.spec_from_file_location("winrelease", Path(__file__).with_name("release.py"))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class PackagingTests(unittest.TestCase):
    def test_seed_is_an_explicit_allowlist(self):
        for name in ("apps/demo/src/App.tsx", "apps/demo-api/app/main.py", "pnpm-lock.yaml"):
            self.assertTrue(release.seed_file(name), name)
        for name in (".git/config", ".env", "apps/demo/.env", ".worktrees/sample",
                     "apps/api/data/agenthub.sqlite3", "apps/api/app/main.py",
                     "apps/demo/node_modules/n", "apps/demo/../secret", "apps/web/.next/history"):
            self.assertFalse(release.seed_file(name), name)

    def test_terminal_rejects_unpinned_dependency(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            package = root/"apps/desktop/node_modules/@xterm/xterm"
            package.mkdir(parents=True)
            (package/"package.json").write_text('{"name":"@xterm/xterm","version":"0.0.0"}')
            with self.assertRaisesRegex(ValueError, "Unexpected desktop dependency"):
                release.terminal_packages(root, root/"output")

    def test_no_overwrite_or_output_inside_checkout(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                release.new_output(root, root.parent)
            with self.assertRaises(ValueError):
                release.new_output(root/"rc", root)
            release.new_output(root/"release", root/"source")
            self.assertTrue((root/"release").is_dir())
            with self.assertRaises(ValueError):
                release.new_output(root/"release", root/"source")

    def test_scrub_debug_paths_or_refuse(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            file = root/"chunk.js"
            file.write_text(r'compiled "C:\Users\example\private\.next"')
            with self.assertRaises(ValueError):
                release.audit(root)
            file.write_text('console.log("hello")')
            release.audit(root)
            (root/".env.local").write_text("nothing")
            with self.assertRaises(ValueError):
                release.audit(root)


if __name__ == "__main__":
    unittest.main()
