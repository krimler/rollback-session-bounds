"""
FastAPI example: reading, validating, and propagating the X-Epoch header.

This demonstrates a gateway service that:
  1. Reads X-Epoch from incoming client requests via a FastAPI dependency.
  2. Returns HTTP 409 Conflict when the client epoch is stale.
  3. Propagates X-Epoch to downstream backend services on every outbound call.

Architecture:
    Client  --->  Gateway (this file)  --->  Backend service
            X-Epoch                    X-Epoch

Usage:
    pip install fastapi uvicorn httpx
    uvicorn fastapi_epoch_propagation:app --port 8000

    # Successful request (epoch matches server):
    curl -H "X-Epoch: 0.0" http://localhost:8000/kv/mykey

    # Stale epoch -> 409 Conflict:
    curl -H "X-Epoch: 99.0" http://localhost:8000/kv/mykey

    # Trigger a rollback, then observe the next request gets 409:
    curl -X POST http://localhost:8000/admin/rollback/5
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

app = FastAPI(title="Epoch Propagation Example")

# ---------------------------------------------------------------------------
# Epoch helpers
# ---------------------------------------------------------------------------


@dataclass
class Epoch:
    """Rollback counter + checkpoint target ID."""

    rc: int = 0
    tid: int = 0

    @classmethod
    def parse(cls, raw: str) -> Epoch:
        """Parse 'rc.tid' from X-Epoch header value."""
        parts = raw.split(".")
        if len(parts) != 2:
            raise ValueError(f"bad epoch format: {raw!r}")
        return cls(rc=int(parts[0]), tid=int(parts[1]))

    def format(self) -> str:
        return f"{self.rc}.{self.tid}"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Epoch):
            return NotImplemented
        return self.rc == other.rc and self.tid == other.tid


# ---------------------------------------------------------------------------
# Server state (in production, your consensus layer manages this)
# ---------------------------------------------------------------------------

current_epoch = Epoch(rc=0, tid=0)
store: dict[str, str] = {"mykey": "hello", "config": "v1"}

# Simulated downstream backend URL.  Set to None to skip real HTTP calls.
BACKEND_URL: str | None = None


# ---------------------------------------------------------------------------
# Dependency: validate X-Epoch and return 409 on stale
# ---------------------------------------------------------------------------


def require_fresh_epoch(x_epoch: str = Header("0.0")) -> Epoch:
    """FastAPI dependency that rejects stale epochs with HTTP 409.

    Inject this into any route via Depends(require_fresh_epoch).
    The client must send a current X-Epoch header or receive a 409.
    """
    client_epoch = Epoch.parse(x_epoch)
    if client_epoch != current_epoch:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "STALE_EPOCH",
                "current_epoch": current_epoch.format(),
                "client_epoch": client_epoch.format(),
            },
            headers={"X-Epoch": current_epoch.format()},
        )
    return client_epoch


# ---------------------------------------------------------------------------
# Propagation: attach X-Epoch when calling downstream services
# ---------------------------------------------------------------------------


async def call_downstream(
    method: str, path: str, epoch: Epoch, **kwargs
) -> httpx.Response:
    """Make an HTTP call to the downstream backend, propagating X-Epoch.

    This ensures every hop in a service mesh carries the epoch so downstream
    services can also detect stale requests.
    """
    if BACKEND_URL is None:
        raise RuntimeError("BACKEND_URL not configured")

    headers = kwargs.pop("headers", {})
    headers["X-Epoch"] = epoch.format()

    async with httpx.AsyncClient() as client:
        response = await client.request(
            method,
            f"{BACKEND_URL}{path}",
            headers=headers,
            **kwargs,
        )

    # If downstream itself returns 409, propagate it back to our caller.
    if response.status_code == 409:
        downstream_epoch = response.headers.get("X-Epoch", current_epoch.format())
        raise HTTPException(
            status_code=409,
            detail={
                "error": "STALE_EPOCH",
                "source": "downstream",
                "current_epoch": downstream_epoch,
            },
            headers={"X-Epoch": downstream_epoch},
        )

    return response


# ---------------------------------------------------------------------------
# Exception handler: ensure 409 responses always carry X-Epoch
# ---------------------------------------------------------------------------


@app.exception_handler(HTTPException)
async def epoch_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    headers = dict(exc.headers) if exc.headers else {}
    if exc.status_code == 409:
        headers.setdefault("X-Epoch", current_epoch.format())
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail}
        if not isinstance(exc.detail, dict)
        else exc.detail,
        headers=headers,
    )


# ---------------------------------------------------------------------------
# Middleware: stamp X-Epoch on every successful response
# ---------------------------------------------------------------------------


@app.middleware("http")
async def attach_epoch_header(request: Request, call_next) -> Response:
    response = await call_next(request)
    response.headers["X-Epoch"] = current_epoch.format()
    return response


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/kv/{key}")
async def read_key(key: str, epoch: Epoch = Depends(require_fresh_epoch)):
    """Read a key. Epoch validation happens in the dependency."""
    if BACKEND_URL is not None:
        resp = await call_downstream("GET", f"/internal/kv/{key}", epoch)
        return resp.json()

    value = store.get(key)
    if value is None:
        raise HTTPException(status_code=404, detail="not found")
    return {"key": key, "value": value, "epoch": current_epoch.format()}


@app.post("/kv/{key}")
async def write_key(
    key: str, request: Request, epoch: Epoch = Depends(require_fresh_epoch)
):
    """Write a key. Epoch validation happens in the dependency."""
    body = await request.json()
    value = body.get("value", "")

    if BACKEND_URL is not None:
        resp = await call_downstream("POST", f"/internal/kv/{key}", epoch, json=body)
        return resp.json()

    store[key] = value
    return {"key": key, "value": value, "epoch": current_epoch.format()}


@app.post("/admin/rollback/{checkpoint_id}")
async def trigger_rollback(checkpoint_id: int):
    """Simulate a rollback. Advances the rollback counter."""
    global current_epoch
    current_epoch = Epoch(rc=current_epoch.rc + 1, tid=checkpoint_id)
    return {"new_epoch": current_epoch.format()}


# ---------------------------------------------------------------------------
# Client example (retry on 409)
# ---------------------------------------------------------------------------
#
# import httpx
#
# class EpochAwareClient:
#     """HTTP client that handles X-Epoch and retries once on 409."""
#
#     def __init__(self, base_url: str):
#         self.base_url = base_url
#         self.epoch = "0.0"
#
#     async def request(self, method: str, path: str, **kwargs) -> httpx.Response:
#         headers = kwargs.pop("headers", {})
#         for attempt in range(2):
#             headers["X-Epoch"] = self.epoch
#             async with httpx.AsyncClient() as client:
#                 resp = await client.request(
#                     method, f"{self.base_url}{path}", headers=headers, **kwargs
#                 )
#             # Always read the server's epoch from the response.
#             self.epoch = resp.headers.get("X-Epoch", self.epoch)
#             if resp.status_code == 409:
#                 continue  # Retry with updated epoch
#             return resp
#         raise RuntimeError("STALE_EPOCH: exhausted retries")
#
#     async def get(self, key: str) -> dict:
#         resp = await self.request("GET", f"/kv/{key}")
#         resp.raise_for_status()
#         return resp.json()
#
#     async def put(self, key: str, value: str) -> dict:
#         resp = await self.request("POST", f"/kv/{key}", json={"value": value})
#         resp.raise_for_status()
#         return resp.json()
