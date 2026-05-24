"""
FastAPI middleware that adds epoch-based rollback detection.

Drop this into your existing FastAPI app. Every response gets an X-Epoch header.
If a client sends a stale epoch, it gets a 409 with the current epoch.

Usage:
    uvicorn python_http_middleware:app --reload
    curl -H "X-Epoch: 0.0" http://localhost:8000/read/mykey
"""

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

app = FastAPI()

# Server state. In production this comes from your consensus layer.
current_epoch = {"rc": 0, "tid": 0}
store = {"mykey": "hello", "config": "v1"}


def parse_epoch(header: str) -> dict:
    """Parse 'rc.tid' from X-Epoch header."""
    if not header:
        return {"rc": 0, "tid": 0}
    parts = header.split(".")
    return {"rc": int(parts[0]), "tid": int(parts[1])}


def format_epoch(epoch: dict) -> str:
    return f"{epoch['rc']}.{epoch['tid']}"


@app.middleware("http")
async def epoch_gate(request: Request, call_next):
    """Reject requests with stale epoch. Attach current epoch to every response."""
    client_epoch_str = request.headers.get("X-Epoch", "0.0")
    client_epoch = parse_epoch(client_epoch_str)

    if client_epoch != current_epoch:
        return JSONResponse(
            status_code=409,
            content={"error": "STALE_EPOCH", "current_epoch": format_epoch(current_epoch)},
            headers={"X-Epoch": format_epoch(current_epoch)},
        )

    response = await call_next(request)
    response.headers["X-Epoch"] = format_epoch(current_epoch)
    return response


@app.get("/read/{key}")
async def read_key(key: str):
    value = store.get(key)
    if value is None:
        return JSONResponse(status_code=404, content={"error": "not found"})
    return {"key": key, "value": value}


@app.post("/write/{key}")
async def write_key(key: str, request: Request):
    body = await request.json()
    store[key] = body["value"]
    return {"key": key, "value": body["value"]}


@app.post("/admin/rollback/{checkpoint_id}")
async def trigger_rollback(checkpoint_id: int):
    """Simulate a rollback. In production, your consensus layer does this."""
    global current_epoch
    current_epoch = {"rc": current_epoch["rc"] + 1, "tid": checkpoint_id}
    return {"new_epoch": format_epoch(current_epoch)}


# --- Client example ---
# import httpx
#
# class EpochClient:
#     def __init__(self, base_url):
#         self.base_url = base_url
#         self.epoch = "0.0"
#
#     def get(self, key):
#         for _ in range(2):  # at most 1 retry
#             resp = httpx.get(
#                 f"{self.base_url}/read/{key}",
#                 headers={"X-Epoch": self.epoch},
#             )
#             self.epoch = resp.headers.get("X-Epoch", self.epoch)
#             if resp.status_code == 409:
#                 continue  # retry with updated epoch
#             return resp.json()
#         raise RuntimeError("failed after retry")
