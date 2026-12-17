"""Run from the checkout root after normal AgentHub dependency setup."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import uvicorn
from fastapi.staticfiles import StaticFiles

from api import create_app


def build_app(output):
    subprocess.run(["node", str(Path(__file__).with_name("build.mjs")), output], check=True)
    app = create_app()
    app.mount("/", StaticFiles(directory=output, html=True))
    return app


if __name__ == "__main__":
    with TemporaryDirectory(prefix="agenthub-refund-") as output:
        uvicorn.run(build_app(output), host="127.0.0.1", port=5186, ws="none")
