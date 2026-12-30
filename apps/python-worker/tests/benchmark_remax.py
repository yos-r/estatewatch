"""Compare two local wire formats with identical listing IDs and titles."""
import json
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import perf_counter
from uuid import UUID

import httpx
from bs4 import BeautifulSoup

from estatewatch.config import SHARED
from estatewatch.httpx_client import decode_json
from estatewatch.sources.remax.parser import parse_search


def json_records(response):
    items, _ = parse_search(decode_json(response))
    return [(item.external_id, item.fields["ListingDescriptions"][0]["Description"]) for item in items]


def html_records(response):
    soup = BeautifulSoup(response.content, "lxml")
    return [(node["data-id"], node.h2.get_text()) for node in soup.select("article[data-id]")]


def main():
    hits = json.loads((SHARED / "fixtures/remax/page1.json").read_text())["value"]
    json_body = json.dumps({"@odata.count": len(hits), "value": hits}, ensure_ascii=False).encode()
    cards = []
    for hit in hits:
        content = hit["content"]
        identifier = str(UUID(content["ListingKey"]))
        title = escape(content["ListingDescriptions"][0]["Description"])
        cards.append(f'<article data-id="{identifier}"><h2>{title}</h2></article>')
    html_body = ('<!doctype html><meta charset="utf-8"><main>' + "".join(cards) + "</main>").encode()
    formats = {
        "/json": ("application/json", json_body, json_records),
        "/html": ("text/html; charset=utf-8", html_body, html_records),
    }

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            media, body, _ = formats[self.path]
            self.send_response(200)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    trials = 30
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}") as client:
                assert json_records(client.get("/json")) == html_records(client.get("/html"))
                for path, (_, body, parser) in formats.items():
                    request_time = parse_time = 0.0
                    listings = 0
                    started = perf_counter()
                    for _ in range(trials):
                        start_request = perf_counter()
                        response = client.get(path)
                        response.raise_for_status()
                        request_time += perf_counter() - start_request
                        start_parse = perf_counter()
                        listings += len(parser(response))
                        parse_time += perf_counter() - start_parse
                    print(
                        f"{path}: {1000 * (perf_counter() - started):.2f} ms total, "
                        f"{trials} requests, {1000 * request_time / trials:.2f} ms/request, "
                        f"{len(body)} body bytes/request, {listings} listings, "
                        f"{1000 * parse_time / trials:.3f} ms/parse, {trials / listings:.2f} requests/listing"
                    )
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
