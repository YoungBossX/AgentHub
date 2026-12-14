# Windows x64 portable build

This is a local, unsigned release candidate, not a public deployment. Read [the user guide](PORTABLE.md) for prerequisites, data boundaries and rollback. Keep a short clean checkout, a fixed build cache and a new staging directory on local Windows storage. Never build from a working developer profile. Use Git for Windows, a Python 3.12+ build interpreter, Node 24.24.0 and the repo-pinned pnpm for the build. Grant the current user normal symbolic-link support before testing.

## Input cache

The offline assembler performs no downloads, installs, service changes, signing or uploads. Prepare these reviewed artifacts outside Git before building; do not include any login data. The assembler checks the binary archives against fixed SHA-256 values, the Electron archive against the npm package checksum list and the 32 wheels against [windows-wheels.json](windows-wheels.json).

- `electron-v45.3.4-win32-x64.zip`: [official release](https://github.com/electron/electron/releases/download/v45.3.4/electron-v45.3.4-win32-x64.zip).
- `py314/python-3.14.11-embed-amd64.zip`: [PSF Windows embeddable distribution](https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip).
- `node-lts/package/bin/node.exe`: the [Node x64 binary](https://nodejs.org/dist/v24.24.0/win-x64/node.exe), and `node-lts/LICENSE`: the [matching license](https://raw.githubusercontent.com/nodejs/node/v24.24.0/LICENSE). Verify Authenticode separately using Get-AuthenticodeSignature on Node and the extracted PSF executable.
- `wheel-ready/`: exact PyPI filenames in the wheel lock, using cp314 win_amd64 rather than free-threaded cp314t for native packages. Keep the wheel metadata and bundled licenses.
- `pnpm-10.34.10.tgz`: [registry archive](https://registry.npmjs.org/pnpm/-/pnpm-10.34.10.tgz). This **runtime** pin includes cross-spawn 7.1.2. The portable-only Git seed matches this version; the local preview launcher disables version auto-switch and enables offline mode. The project build tool stays separate.

The desktop dependency tree must include the pinned xterm packages and node-pty Windows x64 prebuild. The assembler copies only the required renderer assets, ConPTY runtime, package metadata and licenses. No native compilation is required. On a development checkout with Electron installed, run the isolated terminal smoke using the Electron executable with apps/desktop/terminal-smoke.mjs as its entry point.

## Recipe

Run on a clean committed revision with no prior .next. Use absolute cache, release and short scratch paths, all outside the checkout. The output folder, ZIP and checksum must not already exist. The application launcher and test harnesses use only their own child processes and profiles. No provider credentials should be set up for these tests.

```powershell
$env:NEXT_TELEMETRY_DISABLED = "1"
pnpm install --frozen-lockfile --ignore-scripts
pnpm --filter @agenthub/web run build
pnpm --filter @agenthub/desktop check
pnpm run test:local
python -B apps/desktop/release-test.py
python -B -u apps/desktop/release.py --deps $pwd --web $pwd --assets $cache --output $candidate
Get-FileHash -Algorithm SHA256 "$candidate.zip"
python -m zipfile -t "$candidate.zip"
python -m zipfile -e "$candidate.zip" $scratch
$unpacked = Join-Path $scratch (Split-Path $candidate -Leaf)
$gitDir = Split-Path (Get-Command git.exe).Source
node apps/desktop/portable-smoke.mjs $unpacked $gitDir
node apps/desktop/executable-smoke.mjs $unpacked $gitDir $scratch
```

Stop on any nonzero exit. Compare the hash to the emitted .zip.sha256; independently inspect release.json, third-party.json and signing state. A local smoke requires free loopback ports 18387/18388, 18481/18482, a separate Vite preview port and installed sandboxed Edge or Chrome. The executable test sets a temporary user data directory and a deliberately restricted child PATH, forces the built-in failure fixture and explicitly selects scripted fallback. It does **not** establish a real provider run. Never publish a staging folder used for smoke tests. Use `--rehearse` only for uncommitted testing: it annotates the build and omits the archive.
