from contextlib import asynccontextmanager
import tempfile
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.accounts import router as accounts_router
from app.api.datasets import router as datasets_router
from app.database.session import check_database_connection, initialize_database
from app.services.csv_inspection import MAX_UPLOAD_BYTES

MAX_MULTIPART_OVERHEAD_BYTES = 64 * 1024
MAX_UPLOAD_REQUEST_BYTES = MAX_UPLOAD_BYTES + MAX_MULTIPART_OVERHEAD_BYTES


class DatasetRequestSizeLimit:
    """Bound dataset request bodies before FastAPI parses multipart data."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] not in {"/datasets/upload", "/datasets/clean", "/datasets"} or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        declared_oversized = False
        if content_length is not None:
            try:
                declared_oversized = int(content_length) > MAX_UPLOAD_REQUEST_BYTES
            except ValueError:
                pass

        total_bytes = 0
        with tempfile.SpooledTemporaryFile(max_size=64 * 1024, mode="w+b") as request_body:
            saw_request_message = False
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                if message["type"] == "http.request":
                    saw_request_message = True
                    body_chunk = message.get("body", b"")
                    total_bytes += len(body_chunk)
                    if total_bytes > MAX_UPLOAD_REQUEST_BYTES:
                        await self._send_too_large(send)
                        return
                    request_body.write(body_chunk)
                    if not message.get("more_body", False):
                        break

            if declared_oversized:
                await self._send_too_large(send)
                return

            request_body.seek(0)
            replayed_bytes = 0
            empty_body_replayed = False

            async def bounded_receive() -> Message:
                nonlocal replayed_bytes, empty_body_replayed
                if replayed_bytes < total_bytes or (saw_request_message and not empty_body_replayed):
                    body_chunk = request_body.read(64 * 1024)
                    replayed_bytes += len(body_chunk)
                    empty_body_replayed = True
                    return {
                        "type": "http.request",
                        "body": body_chunk,
                        "more_body": replayed_bytes < total_bytes,
                    }
                return await receive()

            await self.app(scope, bounded_receive, send)

    @staticmethod
    async def _send_too_large(send: Send) -> None:
        body = b'{"detail":{"code":"request_too_large","message":"Multipart upload request exceeds the allowed size."}}'
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    initialize_database()
    yield


app = FastAPI(title="IntentIQ API", lifespan=lifespan)
app.add_middleware(DatasetRequestSizeLimit)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(accounts_router)
app.include_router(datasets_router)


@app.get("/health")
def health_check():
    database_status = "connected" if check_database_connection() else "unavailable"
    return {
        "status": "ok",
        "service": "IntentIQ API",
        "database": {"status": database_status},
    }
