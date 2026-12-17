"""Exercise a running DocTrace container the way a demo visitor would.

Usage: python tests/smoke_container.py http://localhost:7860

Standard library only. Needs DEMO_MODE=true and no GEMINI_API_KEY in the container: a
question then runs the real search and reranking, and must stop at the missing key.
"""

from __future__ import annotations

import http.cookiejar
import json
import sys
import time
import urllib.request
from pathlib import Path

BASE = sys.argv[1].rstrip("/")
SAMPLE = Path(__file__).resolve().parent.parent / "frontend" / "public" / "sample-handbook.txt"
opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
)


def call(path: str, body: bytes | None = None, content_type: str = "application/json") -> str:
    request = urllib.request.Request(BASE + path, data=body, headers={"Content-Type": content_type})
    with opener.open(request, timeout=600) as response:
        return response.read().decode("utf-8")


def upload(name: str, content: bytes) -> dict:
    boundary = "doctrace-smoke"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
        "Content-Type: text/plain\r\n\r\n"
    ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
    item = json.loads(call("/api/documents", body, f"multipart/form-data; boundary={boundary}"))
    assert item["items"][0]["status"] == "ingested", item
    return item["items"][0]["result"]


def ask(question: str) -> None:
    payload = {"question": question, "conversation_id": f"smoke-{time.time()}"}
    stream = call("/api/chat/stream", json.dumps(payload).encode())
    # Reaching the LLM step proves retrieval and reranking both worked
    assert "event: error" in stream and "API key is not configured" in stream, stream


def timed(label: str, action) -> None:
    start = time.perf_counter()
    action()
    print(f"{label:<38}{time.perf_counter() - start:7.1f}s", flush=True)


def wait_until_healthy() -> None:
    deadline = time.monotonic() + 300
    while True:
        try:
            assert json.loads(call("/api/health"))["demo_mode"] is True
            return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)


def main() -> None:
    timed("Start", wait_until_healthy)
    timed("Guest account", lambda: call("/api/auth/guest", b""))
    timed("Upload sample document", lambda: upload("sample-handbook.txt", SAMPLE.read_bytes()))
    timed("First question (search + rerank)", lambda: ask("How many days of annual leave?"))
    timed("Second question (search + rerank)", lambda: ask("When are beans roasted?"))
    pages = "\n\n".join(
        f"Section {i}. " + "The roastery logs every batch and cites the page it came from. " * 11
        for i in range(70)
    )
    # Several visitors, each with a near-maximum document, to check memory stays bounded
    for visitor in range(1, 4):
        timed(f"Visitor {visitor}: guest account", lambda: call("/api/auth/guest", b""))
        timed(f"Visitor {visitor}: {len(pages) // 1000} KB upload", lambda: upload("large.txt", pages.encode()))
        for question in ("What does section 42 say about batches?", "Who logs every batch?"):
            timed(f"Visitor {visitor}: question", lambda: ask(question))


if __name__ == "__main__":
    main()
