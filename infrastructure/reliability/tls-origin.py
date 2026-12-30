"""Small HTTP/1.1 origin with explicit TLS trust and socket reuse evidence."""
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = b"<p>verified TLS lab origin</p>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Lab-Connection", str(self.client_address[1]))
        self.send_header("X-Lab-Proxy-Auth-Received", str("Proxy-Authorization" in self.headers).lower())
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain("/certs/server.pem", "/certs/server.key")
with ThreadingHTTPServer(("0.0.0.0", 8443), Handler) as server:
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
