import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from hermes_digitalocean_microvm.api import _MicroVMAPI


def test_resume_accepts_success_without_documented_response_body():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        api = _MicroVMAPI.for_loopback_tests("fictional-token", server.server_address)
        assert api.resume("vm-test-1") == {}
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
