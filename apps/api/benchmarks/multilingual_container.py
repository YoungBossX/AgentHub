"""Opt-in, local-only Python exercise runner for an existing AgentHub validation image."""
import json
import os
import re
import subprocess

from benchmarks.multilingual_eval import PYTHON, require


def command(image):
    require(re.fullmatch("sha256:[0-9a-f]{64}", image), "Expected a local immutable Python image ID")
    endpoint = "npipe:////./pipe/dockerDesktopLinuxEngine" if os.name == "nt" else "unix:///var/run/docker.sock"
    return ["docker", "--host", endpoint]


def isolated(jobs, image):
    docker = command(image)
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {"PATH", "SYSTEMROOT", "HOME", "USERPROFILE", "TEMP", "TMP", "PATHEXT"}}
    inspection = subprocess.run([*docker, "image", "inspect", image], capture_output=True, env=env, timeout=10)
    require(inspection.returncode == 0, "Python image unavailable locally")
    meta, = json.loads(inspection.stdout)
    config = meta["Config"]
    require(meta["Id"] == image and meta["Os"] == "linux" and not config.get("Volumes")
            and config.get("Labels", {}).get("io.agenthub.validation.profile") == "fastapi-contract-v1",
            "Wrong validation image")
    # Only this fixed container entry point handles candidates. No user code enters argv.
    driver = ("import signal\nsignal.alarm(15)\n__name__ = 'isolated'\n" + PYTHON.read_text(encoding="utf8")
              + "\nprint(json.dumps([evaluate(job) for job in json.load(sys.stdin)]))")
    args = [*docker, "run", "--rm", "--interactive", "--pull=never", "--network=none",
            "--read-only", "--ipc=none", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--user=10001:10001", "--memory=192m", "--memory-swap=192m", "--cpus=1",
            "--pids-limit=16", "--ulimit=cpu=6:8", "--ulimit=fsize=0:0", "--log-driver=none",
            "--entrypoint=/usr/local/bin/python", image, "-I", "-S", "-B", "-c", driver]
    result = subprocess.run(args, env=env, input=json.dumps(jobs).encode(), capture_output=True, timeout=30)
    require(result.returncode == 0, "Isolated Python validation failed")
    answers = json.loads(result.stdout)
    require(isinstance(answers, list) and len(answers) == len(jobs), "Incomplete Python output")
    return answers
