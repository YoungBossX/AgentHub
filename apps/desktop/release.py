"""Build an unsigned, local-only Windows x64 portable candidate from verified inputs.
No downloads, no dependency installations, no code signing or uploads.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PYTHON = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
NODE = "48d1892809ac34d21aed7b21b3fbf6d6a4273b34a6637215e02f2d8fcefcb38e"
NODE_LICENSE = "0d3371e921ea91519c5fb046f169eb2fb3ac3a9cee53d06a7e87604425dc491b"
ELECTRON = "11bbee3c799820f73f0e54184380ff84bf1c604ce8861a0ab25da69c1fad1ed4"
ELECTRON_ZIP = "b177908b5c48dad990612d7861fc8f03f8c06be0ca3351383a83cc11dd8e9144"
PNPM = "e1e379211d52c551571212c14ec5def5de6634ca3833e522088ae0ef9b796bc9"
SEED = {
    ".gitignore", "package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "tsconfig.base.json",
    "scripts/local-api.py", "scripts/demo-backend-check.py", "scripts/demo-build-smoke.test.mjs",
    "scripts/demo-validation-build.mjs", "scripts/demo-requirement-check.mjs",
    "scripts/preview-serving-paths.mjs", "scripts/preview-vite.config.mjs", "scripts/preview-picker.mjs",
    "scripts/workflow-contacts-check.mjs", "scripts/workflow-api-bridge.py",
    "patches/braces@3.0.3.patch", "patches/monaco-editor@0.56.0.patch",
}
EXCLUDED = {".git", ".cache", "__pycache__", ".venv", ".worktrees", ".npmrc", ".yarnrc", "data.sqlite3"}


def safe(name):
    path = PurePosixPath(name)
    return not path.is_absolute() and not any(
        p in EXCLUDED or p in {"..", ""} or p.startswith(".env") or ":" in p or "\\" in p
        for p in path.parts
    ) and path.suffix.lower() not in {".sqlite", ".sqlite3", ".db", ".pyc", ".pyo", ".log"}


def seed_file(name):
    if not safe(name) or "node_modules" in PurePosixPath(name).parts:
        return False
    return name in SEED or name.startswith(("apps/demo/", "apps/demo-api/", "containers/validation/"))


def new_output(folder, source):
    if folder.exists() or folder.resolve().is_relative_to(source.resolve()):
        raise ValueError("Output must be a new directory outside the source tree.")
    folder.mkdir(parents=True)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(path, digest):
    if sha(path) != digest:
        raise ValueError("Unexpected digest: " + path.name)


def git(*args, root=ROOT):
    return subprocess.check_output(["git", "-C", str(root), *args], encoding="utf-8").strip()


def copy_file(src, dst):
    if src.is_symlink() or not src.is_file():
        raise ValueError("Expected regular file: " + src.name)
    dst.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(src, dst)


def tree(src, dst, ignore=()):
    def exclusions(directory, names):
        denied = set(ignore)
        for item in names:
            candidate = Path(directory)/item
            if not safe(item) or item in denied:
                denied.add(item)
            elif candidate.lstat().st_file_attributes & 0x400:
                raise ValueError("Unexpected reparse point: " + item)
        return denied
    if os.name == "nt":
        src, dst = (Path("\\\\?\\" + str(path.absolute())) for path in (src, dst))
    shutil.copytree(src, dst, ignore=exclusions, dirs_exist_ok=True)


def audit(root):
    pattern = re.compile(rb"[a-z]:[\\/]+users[\\/]+[^\\/\"':\r\n]+[\\/]+", re.I)
    # Literal examples in the pinned upstream distributions. Keep scanning
    # the remainder of each file and all actual application output.
    literals = {
        "python/Lib/site-packages/click/utils.py": b"C:\\Users\\<user>\\AppData\\",
        "python/Lib/site-packages/watchfiles/filters.py": b"C:\\\\Users\\\\user\\\\.cache",
    }
    for subdir in ("", "esm/"):
        prefix = "web/node_modules/next/dist/" + subdir
        literals[prefix + "server/patch-error-inspect.js"] = b"C:\\Users\\foo\\APP\\"
        literals[prefix + "next-devtools/server/launch-editor.js"] = b"C:\\Users\\myusername\\Downloads\\"
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if not safe(name) or path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
            raise ValueError("Disallowed packaged file: " + name)
        if path.is_file() and path.suffix in {".json", ".js", ".cjs", ".mjs", ".py", ".html", ".txt", ".yaml"}:
            raw = path.read_bytes()
            if name.removeprefix("resources/runtime/") in literals:
                raw = raw.replace(literals[name.removeprefix("resources/runtime/")], b"")
            if pattern.search(raw):
                raise ValueError("Build path embedded in " + name)


def package_graph(sources, target, boundary):
    """Materialize pnpm dependencies as ordinary folders, never ship machine-local links."""
    seen = {}
    pending = [(Path(src).resolve(strict=True), target/name, name) for name, src in sources.items()]
    versions = {}
    while pending:
        source, dest, name = pending.pop(0)
        if not source.is_relative_to(boundary.resolve()) or not safe(name):
            raise ValueError("Dependency outside declared tree: " + name)
        if dest in seen:
            if seen[dest] != source:
                raise ValueError("Dependency resolution collision: " + name)
            continue
        seen[dest] = source
        meta = json.loads((source/"package.json").read_text(encoding="utf-8"))
        versions[name + "@" + meta["version"]] = str(meta.get("license", "see bundled package"))
        tree(source, dest, ("node_modules",))
        required = meta.get("dependencies", {})
        names = set(required) | set(meta.get("optionalDependencies", {})) | set(meta.get("peerDependencies", {}))
        for package in sorted(names):
            if not safe(package):
                raise ValueError("Invalid dependency name.")
            # Resolving a peer from a pnpm package is relative to its physical location.
            candidate = next((p/"node_modules"/package for p in (source, *source.parents)
                              if p.is_relative_to(boundary.resolve()) and (p/"node_modules"/package/"package.json").is_file()), None)
            if not candidate:
                if package in required and package not in meta.get("optionalDependencies", {}):
                    raise ValueError(f"Missing dependency: {name} -> {package}")
                continue
            candidate = candidate.resolve(strict=True)
            if any(seen.get(p/"node_modules"/package) == candidate for p in (dest, *dest.parents) if p.is_relative_to(target)):
                continue
            if seen.get(target/package) == candidate:
                continue
            base = target/package
            if base in seen or any(path == base and src != candidate for src, path, _ in pending):
                base = dest/"node_modules"/package
            if not any(src == candidate and path == base for src, path, _ in pending):
                pending.append((candidate, base, package))
    return versions


def dependencies(source, project, out, names):
    modules = source/project/"node_modules"
    return package_graph({name: modules/name for name in names}, out, source)


def terminal_packages(source, destination):
    """Ship only the renderer assets and Windows ConPTY runtime used by the desktop."""
    files = {
        "@xterm/xterm": ("lib/xterm.js", "css/xterm.css"),
        "@xterm/addon-fit": ("lib/addon-fit.js",),
        "node-pty": (
            "lib/index.js", "lib/windowsTerminal.js", "lib/windowsPtyAgent.js",
            "lib/windowsConoutConnection.js", "lib/shared/conout.js", "lib/worker/conoutSocketWorker.js",
            "lib/eventEmitter2.js", "lib/terminal.js", "lib/utils.js", "lib/interfaces.js", "lib/types.js",
            "prebuilds/win32-x64/conpty.node", "prebuilds/win32-x64/conpty/conpty.dll",
            "prebuilds/win32-x64/conpty/OpenConsole.exe",
        ),
    }
    pins = json.loads((ROOT/"apps/desktop/package.json").read_text())["dependencies"]
    versions = {}
    for name, items in files.items():
        package = (source/"apps/desktop/node_modules"/name).resolve(strict=True)
        if not package.is_relative_to(source.resolve()):
            raise ValueError("Desktop dependency outside declared tree.")
        meta = json.loads((package/"package.json").read_text(encoding="utf-8"))
        if meta["name"] != name or meta["version"] != pins[name]:
            raise ValueError("Unexpected desktop dependency: " + name)
        for file in ("package.json", "LICENSE", *items):
            if not (package/file).resolve().is_relative_to(package):
                raise ValueError("Invalid terminal asset.")
            copy_file(package/file, destination/name/file)
        versions[name + "@" + meta["version"]] = meta["license"]
    return versions


def build_runtime(args, root):
    assets, deps = args.assets, args.deps
    python = assets/"py314/python-3.14.11-embed-amd64.zip"
    node = assets/"node-lts/package/bin/node.exe"
    electron = assets/"electron-v45.3.4-win32-x64.zip"
    check(python, PYTHON)
    check(node, NODE)
    check(assets/"node-lts/LICENSE", NODE_LICENSE)
    check(electron, ELECTRON_ZIP)
    hashes = json.loads((deps/"apps/desktop/node_modules/electron/checksums.json").read_text())
    if hashes[electron.name] != ELECTRON_ZIP:
        raise ValueError("Electron package and archive checksums disagree.")
    with zipfile.ZipFile(electron) as z:
        for entry in z.infolist():
            if not safe(entry.filename):
                raise ValueError("Disallowed archive member: " + entry.filename)
            if entry.filename != "resources/default_app.asar":
                z.extract(entry, root)
    check(root/"electron.exe", ELECTRON)
    (root/"electron.exe").rename(root/"AgentHub.exe")
    runtime = root/"resources/runtime"
    runtime.mkdir(parents=True)
    copy_file(node, runtime/"node/node.exe")
    copy_file(assets/"node-lts/LICENSE", runtime/"node/LICENSE")
    pnpm = assets/"pnpm-10.34.10.tgz"
    check(pnpm, PNPM)
    destination = runtime/"node/pnpm"
    with tarfile.open(pnpm) as tar:
        for member in tar:
            if not member.isfile() or not member.name.startswith("package/") or not safe(member.name):
                raise ValueError("Unexpected pnpm archive entry: " + member.name)
            target = destination/member.name.removeprefix("package/")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    if json.loads((destination/"dist/node_modules/cross-spawn/package.json").read_text())["version"] != "7.1.2":
        raise ValueError("Unexpected bundled cross-spawn version.")
    (runtime/"node/pnpm.cmd").write_text(
        '@echo off\nsetlocal\nset "npm_config_manage_package_manager_versions=false"\n'
        'set "npm_config_offline=true"\nset "npm_config_update_notifier=false"\n'
        '"%~dp0node.exe" "%~dp0pnpm\\bin\\pnpm.cjs" %*\n')
    with zipfile.ZipFile(python) as z:
        z.extractall(runtime/"python")
    (runtime/"python/python314._pth").write_text("python314.zip\n.\nLib/site-packages\n", encoding="ascii")
    packages = runtime/"python/Lib/site-packages"
    wheel_lock = json.loads((ROOT/"apps/desktop/windows-wheels.json").read_text())
    found = {}
    for name, digest in wheel_lock.items():
        if Path(name).name != name or not name.endswith(".whl"):
            raise ValueError("Invalid wheel name.")
        wheel = assets/"wheel-ready"/name
        check(wheel, digest)
        with zipfile.ZipFile(wheel) as archive:
            for entry in archive.infolist():
                if entry.is_dir():
                    continue
                if not safe(entry.filename) or entry.filename.endswith((".pth", ".exe")):
                    raise ValueError("Unsafe wheel file: " + entry.filename)
                if entry.filename == "greenlet-3.5.3.data/headers/greenlet.h":
                    continue  # C extension development header; not a site-packages module.
                if ".data/" in entry.filename or (packages/entry.filename).exists():
                    raise ValueError("Unexpected wheel layout: " + entry.filename)
                archive.extract(entry, packages)
        found[name.split("-")[0]] = name.split("-")[1]
    versions = {"Python": "3.14.11", "Node": "24.24.0", "Electron": "45.3.4", "pnpm": "10.34.10", "pythonPackages": found,
                "sha256": {python.name: PYTHON, "node.exe": NODE, electron.name: ELECTRON_ZIP,
                           "AgentHub.exe": ELECTRON, pnpm.name: PNPM, "wheels": wheel_lock}}
    versions["rootPackages"] = dependencies(deps, ".", runtime/"deps/node_modules", ["playwright", "typescript"])
    demo = json.loads((ROOT/"apps/demo/package.json").read_text())
    versions["demoPackages"] = dependencies(deps, "apps/demo", runtime/"deps/apps/demo/node_modules",
                                          [*demo["dependencies"], *demo["devDependencies"]])
    for prefix, name, entry in (("", "tsc", "typescript/bin/tsc"), ("apps/demo", "vite", "vite/bin/vite.js")):
        folder = runtime/"deps"/prefix/"node_modules/.bin"
        folder.mkdir(exist_ok=True)
        (folder/(name + ".cmd")).write_text('@node.exe "%~dp0../' + entry + '" %*\n')
    (runtime/"third-party.json").write_text(json.dumps(versions, indent=2, sort_keys=True))
    print("Runtime assembled.", flush=True)


def assemble(args, out, *, rehearsal=False):
    runtime = out/"resources/runtime"
    web_src = args.web/"apps/web"
    app = out/"resources/app"
    revision = git("rev-parse", "HEAD")
    if not rehearsal and (any(git("status", "--porcelain", root=folder) or
                              git("rev-parse", "HEAD", root=folder) != revision
                              for folder in (ROOT, args.web, args.deps))):
        raise ValueError("Use a clean, committed release tree.")
    if not (web_src/".next/BUILD_ID").is_file() or (web_src/".next/standalone").exists():
        raise ValueError("A clean, non-standalone Next production build is required.")
    config = json.loads((web_src/"node_modules/next/package.json").read_text())
    if config["version"] != "16.4.6":
        raise ValueError("Use the reviewed Next.js version.")
    for name in git("ls-files", "-z").split("\0"):
        if not name:
            continue
        if seed_file(name):
            copy_file(ROOT/name, runtime/"seed"/name)
        elif name.startswith(("apps/api/app/", "apps/api/migrations/")) or name in {"apps/api/alembic.ini", "apps/api/requirements.txt"}:
            if not safe(name):
                raise ValueError(name)
            copy_file(ROOT/name, runtime/"api"/name.removeprefix("apps/api/"))
    seed_manifest = runtime/"seed/package.json"
    seed = json.loads(seed_manifest.read_text(encoding="utf-8"))
    seed["packageManager"] = "pnpm@10.34.10"
    seed_manifest.write_text(json.dumps(seed, indent=2) + "\n", encoding="utf-8")
    for file in ("scripts/local-dev.mjs", "scripts/local-port-check.mjs", "apps/desktop/main.mjs",
                 "apps/desktop/system-tray.mjs", "apps/desktop/desktop-tools.mjs", "apps/web/public/brand/agenthub.png",
                 "apps/desktop/portable.mjs", "apps/desktop/window-icon.mjs", "apps/desktop/window-policy.mjs",
                 "apps/desktop/terminal.mjs", "apps/desktop/terminal-policy.mjs", "apps/desktop/terminal-host.cjs",
                 "apps/desktop/terminal-preload.cjs", "apps/desktop/terminal-renderer.js", "apps/desktop/terminal.html"):
        copy_file(ROOT/file, app/file)
    (app/"package.json").write_text(json.dumps({"name":"agenthub-portable", "productName":"AgentHub Portable",
                                              "version":"1.0.0-rc.1", "type":"module", "main":"apps/desktop/main.mjs"}))
    (runtime/"revision.txt").write_text(revision)
    (runtime/"release.json").write_text(json.dumps({
        "commit": revision, "rehearsal": rehearsal, "signed": False,
        "webBuild": (web_src/".next/BUILD_ID").read_text().strip(),
        "lockSha256": sha(ROOT/"pnpm-lock.yaml"),
    }, indent=2))
    web = runtime/"web"
    copy_file(ROOT/"apps/desktop/production-web.cjs", web/"production-web.cjs")
    copy_file(web_src/"package.json", web/"package.json")
    tree(web_src/"public", web/"public")
    tree(web_src/".next", web/".next", ("cache", "dev", "trace", "trace-build", "diagnostics", "types", "build", "lock"))
    for file in (web/".next").rglob("*.map"):
        file.unlink()
    for file in (web/".next").rglob("*.nft.json"):
        file.unlink()
    config_file = web/".next/required-server-files.json"
    if config_file.is_file():
        info = json.loads(config_file.read_text(encoding="utf-8"))
        info["appDir"] = "."
        for key in ("outputFileTracingRoot", "repoRoot"):
            if key in info["config"]:
                info["config"][key] = "."
        if "turbopack" in info["config"]:
            info["config"]["turbopack"]["root"] = "."
        config_file.write_text(json.dumps(info), encoding="utf-8")
        config_file.with_suffix(".js").write_text("self.__SERVER_FILES_MANIFEST=" + json.dumps(info), encoding="utf-8")
    versions = json.loads((runtime/"third-party.json").read_text())
    versions["terminalPackages"] = terminal_packages(args.deps, app/"apps/desktop/node_modules")
    versions["webPackages"] = dependencies(args.web, "apps/web", web/"node_modules",
                                            json.loads((web_src/"package.json").read_text())["dependencies"])
    if "dompurify@3.5.0" not in versions["webPackages"] or "dompurify@3.4.17" in versions["webPackages"]:
        raise ValueError("Expected the reviewed Monaco sanitizer dependency.")
    (runtime/"third-party.json").write_text(json.dumps(versions, indent=2, sort_keys=True))
    copy_file(ROOT/"apps/desktop/PORTABLE.md", out/"README.md")
    audit(out)
    if rehearsal:
        print("Rehearsal only - archive generation disabled.")
        return
    archive = Path(shutil.make_archive(str(out), "zip", root_dir=out.parent, base_dir=out.name))
    digest = sha(archive)
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    print("Candidate", revision, archive, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "deps", "web", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--rehearse", action="store_true", help="Uncommitted staging only, never create an archive.")
    args = parser.parse_args()
    if os.name != "nt" or not all(p.is_absolute() for p in vars(args).values() if isinstance(p, Path)):
        raise ValueError("Use Windows and explicit absolute paths.")
    if any(Path(str(args.output) + suffix).exists() for suffix in (".zip", ".zip.sha256")):
        raise ValueError("Archive already exists.")
    new_output(args.output, ROOT)
    build_runtime(args, args.output)
    assemble(args, args.output, rehearsal=args.rehearse)
