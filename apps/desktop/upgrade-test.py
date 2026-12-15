"""Synthetic local archives only. No binaries are run or installed."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import release
import upgrade


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        for key in ("ELECTRON", "NODE"):
            self.enterContext(patch.object(release, key, hashlib.sha256(b"fake").hexdigest()))

    def fixture(self, version="a", extra=None, rehearsal=False):
        archive = self.base / f"{version}.zip"
        files = {name: b"fake" for name in upgrade.REQUIRED}
        files["resources/runtime/release.json"] = json.dumps({
            "commit": version * 40, "rehearsal": rehearsal, "signed": False,
        })
        files["resources/runtime/revision.txt"] = version * 40
        with zipfile.ZipFile(archive, "w") as z:
            for key, data in {**files, **(extra or {})}.items():
                z.writestr("candidate/" + key, data)
        return archive, release.sha(archive), self.base / version

    def test_switch_back_rechecks_both_versions_and_preserves_data(self):
        old, new = self.fixture(), self.fixture("b")
        upgrade.prepare(*old)
        note = old[2] / "profile" / "note.txt"
        note.write_text("first")
        with self.assertRaises(ValueError):
            upgrade.prepare(*old)
        upgrade.prepare(*new)
        self.assertFalse((new[2] / "profile" / note.name).exists())
        with patch("upgrade.subprocess.Popen") as start:
            with self.assertRaises(ValueError):
                upgrade.run(*new, confirmed=False)
            start.assert_not_called()
            for candidate in (new, old):
                upgrade.run(*candidate, confirmed=True)
                args = start.call_args.args[0]
                self.assertEqual(Path(args[0]), candidate[2] / "program" / "AgentHub.exe")
                self.assertEqual(args[1], "--user-data-dir=" + str(candidate[2] / "profile"))
        self.assertEqual(note.read_text(), "first")

    def test_reject_untrusted_inputs_before_creating_output(self):
        archive, digest, dest = self.fixture()
        for wrong in ("x", "0" * 64):
            with self.assertRaises(ValueError):
                upgrade.prepare(archive, wrong, dest)
        # ZipFile.writestr normalizes Windows separators at creation.
        with self.assertRaises(ValueError):
            upgrade.member_name(zipfile.ZipInfo("candidate/x\\y"))
        for extra in ("../outside", ".env.local", "CON.txt", "agenthub.exe", "x:y", "x/./a", "logs. "):
            with self.assertRaises(ValueError, msg=extra):
                upgrade.prepare(*self.fixture(extra={extra: ""}))
        for entry in ("resources/runtime/revision.txt", "AgentHub.exe", "resources/runtime/node/node.exe"):
            with self.assertRaises(ValueError):
                upgrade.prepare(*self.fixture(extra={entry: "changed"}))
        with self.assertRaises(ValueError):
            upgrade.prepare(*self.fixture(rehearsal=True))
        self.assertFalse(dest.exists())

    def test_refuse_modified_missing_and_extra_files(self):
        for version, kind in zip("abc", ["changed", "missing", "extra"]):
            candidate = self.fixture(version)
            upgrade.prepare(*candidate)
            path = candidate[2] / "program" / "AgentHub.exe"
            if kind == "changed":
                path.write_bytes(b"xxxx")
            elif kind == "missing":
                path.rename(path.with_suffix(".moved"))
            else:
                path.with_suffix(".dll").write_text("extra")
            with self.assertRaises(ValueError):
                upgrade.verify(*candidate)


if __name__ == "__main__":
    unittest.main()
