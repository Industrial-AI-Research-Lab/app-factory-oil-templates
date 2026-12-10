from __future__ import annotations

import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get("DATA_PORT", "8090"))


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", str(Path(__file__).resolve().parent / "data"))).resolve()


class ReadOnlyHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(data_dir()), **kwargs)

    def do_POST(self) -> None:
        self._reject_write()

    def do_PUT(self) -> None:
        self._reject_write()

    def do_PATCH(self) -> None:
        self._reject_write()

    def do_DELETE(self) -> None:
        self._reject_write()

    def _reject_write(self) -> None:
        body = b"write is not allowed"
        self.send_response(405)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    root = data_dir()
    path = root / "supply.sqlite"
    if not path.is_file():
        raise SystemExit(f"database was not created: {path}")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), ReadOnlyHandler)
    print(f"serving {path} on http://0.0.0.0:{PORT}/supply.sqlite")
    server.serve_forever()


if __name__ == "__main__":
    main()
