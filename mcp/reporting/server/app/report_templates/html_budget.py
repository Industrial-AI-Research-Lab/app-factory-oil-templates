import html

from app.errors import ReportError


MAX_EXPANDED_HTML_BYTES = 4 * 1024 * 1024
TEXT_CHUNK_CHARACTERS = 4096


class HtmlBudget:
    def __init__(self, limit=MAX_EXPANDED_HTML_BYTES):
        self.limit = limit
        self.payload = bytearray()

    def append(self, markup):
        for start in range(0, len(markup), TEXT_CHUNK_CHARACTERS):
            self._append_bytes(markup[start:start + TEXT_CHUNK_CHARACTERS].encode("utf-8"))

    def text(self, value):
        # Metadata objects are not visible report text; never stringify them.
        if not isinstance(value, str):
            return
        for start in range(0, len(value), TEXT_CHUNK_CHARACTERS):
            chunk = html.escape(value[start:start + TEXT_CHUNK_CHARACTERS], quote=True)
            self._append_bytes(chunk.encode("utf-8"))

    def _append_bytes(self, chunk):
        if len(self.payload) + len(chunk) > self.limit:
            raise ReportError("TEMPLATE_INVALID", "validate", {
                "reason": "expanded_html_too_large", "limit_bytes": self.limit,
            })
        self.payload.extend(chunk)

    def finish(self):
        return bytes(self.payload)
