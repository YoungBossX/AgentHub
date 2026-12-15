"""Developer tool for verified, side-by-side AgentHub Portable releases.

Use a SHA-256 obtained independently from a trusted source. Keep each archive,
its original destination, and its separate profile. Never migrate user data.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import zipfile

import release


REQUIRED = {
    "AgentHub.exe", "resources/app/package.json", "resources/app/apps/desktop/main.mjs",
    "resources/runtime/node/node.exe", "resources/runtime/python/python.exe",
    "resources/runtime/release.json", "resources/runtime/revision.txt",
    "resources/runtime/web/production-web.cjs", "resources/runtime/seed/package.json",
}


def checked_path(path):
    absolute = path.absolute()
    if (str(absolute).startswith("\\\\") or "#" in str(absolute)
            or absolute.resolve() != absolute or absolute.is_relative_to(release.ROOT)):
        raise ValueError("Use a fixed, local path outside this checkout without redirection or #.")
    return absolute


def member_name(entry):
    name = entry.filename.removesuffix("/")
    kind = stat.S_IFMT(entry.external_attr >> 16)
    if (not release.safe(name.lower()) or len(name) > 1024 or name != entry.orig_filename.removesuffix("/")
            or kind not in {0, stat.S_IFREG, stat.S_IFDIR} or entry.external_attr & 0x400
            or re.search(r'[<>:"|?*\\\x00-\x1f]', name)):
        raise ValueError("Unsafe archive member.")
    parts = name.split("/")
    for part in parts:
        reserved = os.path.isreserved(part) if hasattr(os.path, "isreserved") else PureWindowsPath(part).is_reserved()
        if not part or reserved or part.endswith((" ", ".")) or len(part) > 255:
            raise ValueError("Invalid Windows path.")
    return parts[0], "/".join(parts[1:])


@contextmanager
def candidate(archive, digest):
    if not re.fullmatch("[0-9a-fA-F]{64}", digest):
        raise ValueError("An independently trusted SHA-256 is required.")
    with checked_path(archive).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest.lower():
            raise ValueError("Archive digest mismatch.")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            if len(z.filelist) > 200_000 or sum(i.file_size for i in z.filelist) > 4 * 1024**3:
                raise ValueError("Release exceeds portable package limits.")
            files, seen, roots = {}, set(), set()
            for entry in z.filelist:
                root, relative = member_name(entry)
                roots.add(root)
                key = relative.casefold()
                if len(roots) > 1 or key in seen or (not relative and not entry.is_dir()):
                    raise ValueError("Ambiguous package structure.")
                seen.add(key)
                if not entry.is_dir():
                    files[relative] = entry
            if not REQUIRED.issubset(files):
                raise ValueError("Incomplete portable release.")
            revision = files["resources/runtime/revision.txt"]
            info = files["resources/runtime/release.json"]
            if revision.file_size != 40 or info.file_size > 4096:
                raise ValueError("Invalid release metadata.")
            data = json.loads(z.read(info))
            commit = z.read(revision).decode("ascii")
            if (not isinstance(data, dict) or not re.fullmatch("[0-9a-f]{40}", commit)
                    or data.get("commit") != commit or data.get("rehearsal") is not False):
                raise ValueError("Expected a non-rehearsal release and a matching commit.")
            for name, expected in (("AgentHub.exe", release.ELECTRON), ("resources/runtime/node/node.exe", release.NODE)):
                with z.open(files[name]) as source:
                    if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                        raise ValueError("Unexpected runtime version.")
            yield z, files, commit


def prepare(archive, digest, destination):
    destination = checked_path(destination)
    with candidate(archive, digest) as (z, files, _):
        release.new_output(destination, release.ROOT)
        (destination / "profile").mkdir()
        for name, entry in files.items():
            target = destination / "program" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(entry) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
    return verify(archive, digest, destination)


def verify(archive, digest, destination):
    destination = checked_path(destination)
    program, profile = destination / "program", destination / "profile"
    if not checked_path(program).is_dir() or not checked_path(profile).is_dir():
        raise ValueError("Missing program or profile.")
    with candidate(archive, digest) as (z, files, commit):
        remaining = set(files)
        pending = [program]
        while pending:
            for path in pending.pop().iterdir():
                meta = path.lstat()
                if getattr(meta, "st_file_attributes", 0) & 0x400 or path.is_symlink():
                    raise ValueError("Unexpected link.")
                if path.is_dir():
                    pending.append(path)
                    continue
                name = path.relative_to(program).as_posix()
                if (name not in remaining or not stat.S_ISREG(meta.st_mode)
                        or meta.st_nlink != 1 or meta.st_size != files[name].file_size):
                    raise ValueError("Unexpected release content.")
                with z.open(files[name]) as source:
                    release.check(path, hashlib.file_digest(source, "sha256").hexdigest())
                remaining.remove(name)
        if remaining:
            raise ValueError("Missing release files.")
        return commit


def run(archive, digest, destination, *, confirmed):
    if not confirmed:
        raise ValueError("Explicit --confirm-unsigned required. Exit any running client first.")
    commit = verify(archive, digest, destination)
    program = destination.absolute() / "program"
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("ELECTRON_", "NODE_"))}
    subprocess.Popen([str(program / "AgentHub.exe"), "--user-data-dir=" + str(program.parent / "profile")],
                     cwd=program, env=env)
    return commit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["prepare", "verify", "launch", "rollback"])
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--confirm-unsigned", action="store_true")
    args = parser.parse_args()
    try:
        inputs = args.archive, args.sha256, args.destination
        if args.operation in {"launch", "rollback"}:
            revision = run(*inputs, confirmed=args.confirm_unsigned)
        else:
            revision = (prepare if args.operation == "prepare" else verify)(*inputs)
        print(f"{args.operation}: verified {revision}. Keep this directory and its profile together.")
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as error:
        parser.exit(1, f"Stopped: {error}\n")
