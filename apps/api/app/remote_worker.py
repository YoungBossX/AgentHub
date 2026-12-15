"""Fixed stdin worker on a registered machine; only talks to its own AgentHub API."""
import json
import os
import sys
from http.client import HTTPConnection


class GrantDenied(ValueError):
    pass


def local_api(route, body):
    if route not in ("/remote/worker", "/mobile/action") or len(body) > 32768:
        raise ValueError()
    client = HTTPConnection("127.0.0.1", int(os.getenv("AGENTHUB_API_PORT", "8000")), timeout=185)
    try:
        client.request("POST", route, body, {"Content-Type": "application/json",
                                            "X-AgentHub-Control": "local-workspace"})
        response = client.getresponse()
        data = response.read(262145)
        if route == "/mobile/action" and response.status == 403:
            raise GrantDenied()
        if response.status != 200 or len(data) > 262144:
            raise ValueError()
        return json.loads(data)
    finally:
        client.close()


if __name__ == "__main__":
    try:
        response = local_api("/remote/worker", sys.stdin.buffer.read(32769))
        sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False).encode())
    except Exception:
        sys.exit(1)
