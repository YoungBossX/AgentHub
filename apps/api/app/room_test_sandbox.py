"""One immutable image, one private tmpfs, one read-only test user per candidate."""
from dataclasses import dataclass
import io
import json
import os
import shutil
import subprocess
import tarfile
import time
from uuid import uuid4

from app.config import get_settings
from app.container_runtime import CID, DockerRuntime
from app.managed_projects import PROJECT_MAX_BYTES, PROJECT_MAX_FILES
from app.room_test_drivers import DRIVERS
from app.sandbox_cli import inspect_context
from app.user_patch import text_bytes, validate_path
from app.validation_policy import (
    BACKEND_PROFILE, FRONTEND_PROFILE, RUNTIME_POLICY, ImageBinding, ValidationUnavailable,
    digest, recipe_fingerprint, valid_context_name, valid_image_id,
)

LABEL = "io.agenthub.project-test"
LIMITS = dict(seconds=20, memoryMiB=384, cpus=1, pids=64, maxFiles=32)
TMPFS = "rw,nosuid,nodev,noexec,size=67108864,uid=10001,gid=10001,mode=0755"
ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError)


class CleanupRequired(ValidationUnavailable):
    """Cannot attest the owned container's removal. Stop before any next candidate."""


def binding(kind):
    cfg = get_settings()
    if not cfg.project_tests_enabled or kind not in DRIVERS:
        raise ValidationUnavailable("disabled")
    profile, image = ((FRONTEND_PROFILE, cfg.validation_frontend_image_id) if kind == "frontend"
                      else (BACKEND_PROFILE, cfg.validation_backend_image_id))
    context = cfg.validation_docker_context
    if (not valid_context_name(context) or not valid_image_id(image)
            or any(key.upper().startswith("DOCKER_") for key in os.environ)):
        raise ValidationUnavailable("invalid_config")
    return profile, ImageBinding(image, recipe_fingerprint(profile), "linux/amd64", context)


def policy(kind):
    profile, image = binding(kind)
    return digest(["project-suite-v1", profile, vars(image), DRIVERS[kind], LIMITS, TMPFS])


def connect(kind):
    profile, image = binding(kind)
    executable = shutil.which("docker")
    if not executable:
        raise ValidationUnavailable("docker_missing")
    context = inspect_context(executable, image.context_name)
    runtime = DockerRuntime(None, image.context_name, context, executable=executable)
    runtime.check_image(image, profile)
    return Sandbox(kind, image.image_id, runtime)


def archive(files):
    """Build a regular-file-only stream, never unpack an archive from a project."""
    if not 1 <= len(files) <= PROJECT_MAX_FILES:
        raise ValidationUnavailable("file_count")
    wire = io.BytesIO()
    size = 0
    with tarfile.open(fileobj=wire, mode="w") as output:
        for name in sorted(files):
            validate_path(name)
            data = files[name].encode("utf-8")
            text_bytes(data)
            size += len(data)
            if size > PROJECT_MAX_BYTES or any(p.startswith(".") for p in name.split("/")):
                raise ValidationUnavailable("snapshot_refused")
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o444
            output.addfile(entry, io.BytesIO(data))
    return wire.getvalue()


def create_args(image, nonce):
    if not valid_image_id(image):
        raise ValidationUnavailable("image_refused")
    memory = str(LIMITS["memoryMiB"] << 20)
    args = ["run", "--detach", "--rm", "--pull", "never", "--platform", "linux/amd64",
            "--name", "agenthub-tests-" + nonce, "--label", LABEL + "=" + nonce,
            "--user", "10001:10001", "--init", "--read-only", "--network", "none",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--cpus", str(LIMITS["cpus"]), "--memory", memory, "--memory-swap", memory,
            "--pids-limit", str(LIMITS["pids"]), "--ipc", "none", "--cgroupns", "private",
            "--log-driver", "none", "--no-healthcheck", "--workdir", "/work",
            "--tmpfs", "/work:" + TMPFS, "--entrypoint", "/bin/sleep"]
    for key, value in RUNTIME_POLICY["environment"].items():
        args.extend(["--env", key + "=" + value])
    # Even if the API disappears, PID 1 exits and Docker auto-removes the container.
    return [*args, image, "75"]


def outcome(result, file_count):
    """Only allow bounded counters to leave the sandbox. Never relay process text."""
    if result["status"] != "passed" or result["exitCode"] != 0:
        return dict(status="skipped", reason="timeout" if result["status"] == "timeout" else "runner")
    try:
        record = json.loads(result["stdout"])
        if (not isinstance(record, dict) or set(record) != {"total", "failed", "skipped", "files"}
                or any(type(v) is not int or not 0 <= v <= 100000 for v in record.values())
                or record["files"] != file_count or record["total"] < file_count
                or record["failed"] + record["skipped"] > record["total"]):
            raise ValueError
    except (ValueError, RecursionError):
        return dict(status="skipped", reason="incomplete")
    total, failed, skipped = record["total"], record["failed"], record["skipped"]
    return dict(status="failed" if failed else "skipped" if skipped else "passed",
                total=total, passed=total - failed - skipped, failed=failed, skipped=skipped)


@dataclass
class Sandbox:
    kind: str
    image: str
    runtime: DockerRuntime

    @property
    def context(self):
        return self.runtime.context["contextFingerprint"]

    def _owned(self, cid, nonce, cleanup=False):
        if not CID.fullmatch(cid):
            raise ValidationUnavailable("invalid_container")
        entry, = self.runtime.metadata(["container", "inspect", cid], cleanup=cleanup)
        if (entry["Id"] != cid or entry["Name"] != "/agenthub-tests-" + nonce
                or entry["Image"] != self.image or entry["Config"]["Labels"].get(LABEL) != nonce):
            raise ValidationUnavailable("ownership_changed")
        return entry

    def _check(self, entry):
        cfg, host = entry["Config"], entry["HostConfig"]
        memory = LIMITS["memoryMiB"] << 20
        if (not entry["State"]["Running"] or cfg["User"] != "10001:10001"
                or cfg["Entrypoint"] != ["/bin/sleep"] or cfg["Cmd"] != ["75"]
                or cfg["WorkingDir"] != "/work" or cfg.get("Volumes") or cfg.get("ExposedPorts")
                or self.runtime.parse_environment(cfg["Env"]) != self.runtime.image_environments[self.image]
                or host["NetworkMode"] != "none" or host["ReadonlyRootfs"] is not True
                or host["AutoRemove"] is not True or host["Privileged"] is not False or host["Init"] is not True
                or host["LogConfig"]["Type"] != "none" or host["RestartPolicy"]["Name"] != "no"
                or host["IpcMode"] != "none" or host["CgroupnsMode"] != "private"
                or set(host["CapDrop"]) not in ({"ALL"}, {"all"})
                or host["SecurityOpt"] not in (["no-new-privileges"], ["no-new-privileges:true"])
                or host["Memory"] != memory or host["MemorySwap"] != memory
                or host["NanoCpus"] != LIMITS["cpus"] * 10**9 or host["PidsLimit"] != LIMITS["pids"]
                or any(host.get(k) for k in ("CapAdd", "Devices", "DeviceRequests", "PidMode", "UTSMode",
                                             "PortBindings", "ExtraHosts", "VolumesFrom", "Binds", "Mounts"))
                or host["Tmpfs"] != {"/work": TMPFS}
                or any(m["Type"] != "tmpfs" or m["Destination"] != "/work" for m in entry["Mounts"])):
            raise ValidationUnavailable("isolation_mismatch")

    def _ids(self, selector):
        result = self.runtime.call(["container", "ls", "-a", "-q", "--no-trunc", "--filter", selector], cleanup=True)
        if result["status"] != "passed":
            raise CleanupRequired("cleanup_required")
        return result["stdout"].decode("ascii").splitlines()

    def _remove(self, cid, nonce):
        # A lost create response may still have left a live container. Never
        # remove by name, prefix, label alone, or an unverified returned ID.
        try:
            self.runtime.ensure_context()
            label = "label=" + LABEL + "=" + nonce
            matches = self._ids(label)
            if matches:
                owned, = matches
                if cid and owned != cid:
                    raise CleanupRequired("cleanup_required")
                self._owned(owned, nonce, cleanup=True)
                self.runtime.call(["container", "rm", "--force", owned], cleanup=True)
                if self._ids(label):
                    raise CleanupRequired("cleanup_required")
            if cid and (not CID.fullmatch(cid) or self._ids("id=" + cid)):
                raise CleanupRequired("cleanup_required")
        except ERRORS as exc:
            raise CleanupRequired("cleanup_required") from exc

    def execute(self, files, tests):
        payload = archive(files)
        nonce, cid = uuid4().hex, None
        self.runtime.ensure_context()
        start = time.monotonic()
        try:
            created = self.runtime.call(create_args(self.image, nonce), timeout=15, output_limit=1024)
            if created["status"] != "passed":
                raise ValidationUnavailable("container_unavailable")
            cid = created["stdout"].decode("ascii").strip()
            self._check(self._owned(cid, nonce))
            # The trusted extractor owns the tmpfs. The separate test UID
            # cannot replace a directory, rewrite a test, or alter its inputs.
            copied = self.runtime.call(
                ["exec", "-i", "--user", "10001:10001", cid, "/bin/tar", "--no-same-owner",
                 "--no-same-permissions", "-xf", "-", "-C", "/work"],
                input_data=payload, timeout=15, output_limit=1024)
            if copied["status"] != "passed":
                raise ValidationUnavailable("snapshot_unavailable")
            result = self.runtime.call(
                ["exec", "-i", "--user", "10002:10002", cid, *DRIVERS[self.kind]],
                input_data=json.dumps(tests).encode(), timeout=LIMITS["seconds"], output_limit=8192)
            evidence = outcome(result, len(tests))
        except (KeyError, IndexError, TypeError) as exc:
            raise ValidationUnavailable("invalid_metadata") from exc
        finally:
            self._remove(cid, nonce)
        return dict(**evidence, durationMs=round((time.monotonic() - start) * 1000), cleaned=True)
