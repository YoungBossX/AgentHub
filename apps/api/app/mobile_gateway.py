"""Optional separate loopback listener. Never forward the desktop API or its control surface."""
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse

from app.remote_worker import GrantDenied, local_api

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
HOST = "127.0.0.1:8765"


@app.middleware("http")
async def local_only(request, call_next):
    if (request.headers.getlist("host") != [HOST] or request.url.query
            or request.headers.get("origin", "http://" + HOST) != "http://" + HOST):
        return JSONResponse({}, status_code=403)
    response = await call_next(request)
    response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                             "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff"})
    return response


@app.get("/")
def home():
    nonce = secrets.token_urlsafe(24)
    html = Path(__file__).with_name("mobile.html").read_text(encoding="utf-8").replace("NONCE", nonce)
    csp = f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    return HTMLResponse(html, headers={"Content-Security-Policy": csp})


@app.post("/action")
async def dispatch(request: Request):
    if request.headers.get("content-type") != "application/json" or request.headers.get("x-mobile") != "1":
        raise HTTPException(403)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 32768:
            raise HTTPException(413)
        body.extend(chunk)
    try:
        return await run_in_threadpool(local_api, "/mobile/action", bytes(body))
    except GrantDenied:
        raise HTTPException(403, "访问被拒绝") from None
    except Exception:
        raise HTTPException(409, "操作未确认，请刷新或重新配对") from None


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False, proxy_headers=False)
