"""Private speech worker. No database, recordings, cookie processing or access log."""

import json
import os
import resource
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from asr.decoder import MAX_BYTES, MIN_BYTES, Decoder


class Service(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, address, decoder, token):
        if not token or len(token) < 32:
            raise ValueError("Speech token is required")
        self.decoder = decoder
        self.authorization = b"Bearer " + token.encode()
        self.lock = threading.Lock()
        super().__init__(address, Handler)

    def handle_error(self, request, client_address):
        # Never log client payloads or exception text from a native decoder.
        return


class Handler(BaseHTTPRequestHandler):
    server_version = "RadarSpeech"
    sys_version = ""
    timeout = 12

    def log_message(self, *_):
        return

    def respond(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != "/health":
            return self.respond(404, {})
        self.respond(
            200,
            dict(
                ok=True,
                busy=self.server.lock.locked(),
                abi=10,
                peakRSS=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            ),
        )

    def do_POST(self):
        if self.path != "/internal/v1/transcriptions":
            return self.respond(404, {})
        if not secrets.compare_digest(
            self.headers.get("Authorization", "").encode(), self.server.authorization
        ):
            return self.respond(401, {})
        if (
            self.headers.get("Content-Type") != "application/octet-stream"
            or self.headers.get("Transfer-Encoding")
            or self.headers.get("Content-Encoding")
        ):
            return self.respond(415, {})
        size = self.headers.get("Content-Length", "")
        if not (
            size.isascii()
            and size.isdecimal()
            and len(size) <= 8
            and MIN_BYTES <= int(size) <= MAX_BYTES
            and int(size) % 2 == 0
        ):
            return self.respond(422, {})
        if not self.server.lock.acquire(blocking=False):
            return self.respond(429, {})
        try:
            audio = self.rfile.read(int(size))
            if len(audio) != int(size):
                return self.respond(422, {})
            start = time.monotonic()
            try:
                text = self.server.decoder.transcribe(audio)
            except Exception:
                return self.respond(503, {})
            finally:
                del audio
            if not text:
                return self.respond(422, {})
            self.respond(
                200, dict(text=text, elapsedMs=round((time.monotonic() - start) * 1000))
            )
        finally:
            self.server.lock.release()


if __name__ == "__main__":
    model = Decoder(
        os.environ.get("ASR_LIBRARY", "/speech/libtinyasr.so"),
        os.environ.get("ASR_MODELS", "/speech/models"),
    )
    try:
        with Service(
            (
                os.environ.get("ASR_HOST", "127.0.0.1"),
                int(os.environ.get("ASR_PORT", 8736)),
            ),
            model,
            os.getenv("ASR_TOKEN"),
        ) as server:
            server.serve_forever()
    finally:
        model.close()
