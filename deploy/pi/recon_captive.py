"""Send captive HTTP requests to the local RECon portal."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORTAL = "http://10.42.0.1:8081/"


class CaptiveHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(302)
        self.send_header("Location", PORTAL)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    with ThreadingHTTPServer(("10.42.0.1", 8082), CaptiveHandler) as server:
        server.serve_forever()
