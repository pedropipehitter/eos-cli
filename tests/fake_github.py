"""A tiny stand-in for the parts of the GitHub API that `eos` reaches through gh.

It listens on a Unix socket, which gh supports through its `http_unix_socket`
setting, so the real gh binary can be tested with no network and no account.

Anything it does not understand is added to `unsupported`. A test run that
fails with entries there says nothing about gh itself: this file needs updating.
"""
import json
import os
import re
import socketserver
import threading
from http.server import BaseHTTPRequestHandler

OWNER_REPO = "pedropipehitter/eos-software"


def release(tag, *assets, draft=False, prerelease=False):
    return {"tag": tag, "assets": assets, "draft": draft, "prerelease": prerelease}


class FakeGitHub:
    def __init__(self, socket_path, releases, latest):
        self.releases = {r["tag"]: r for r in releases}
        self.latest = latest
        self.truncate = False  # cut asset downloads off part way
        self.unsupported = []
        self.assets = {}
        for r in releases:
            for name in r["assets"]:
                self.assets[len(self.assets) + 1] = (r["tag"], name)
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def address_string(self):
                return "unix"

            def send(self, status, body, kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                fake.get(self)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                fake.post(self, self.rfile.read(length))

        class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                pass  # gh closes connections it no longer needs

        self.server = Server(socket_path, Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @staticmethod
    def content(tag, name):
        return f"installer {tag} {name}\n".encode() * 2000

    def rest_release(self, r):
        base = f"https://api.github.com/repos/{OWNER_REPO}/releases"
        return {
            "id": 1, "tag_name": r["tag"], "name": r["tag"], "body": "",
            "draft": r["draft"], "prerelease": r["prerelease"],
            "created_at": "2026-01-01T00:00:00Z", "published_at": "2026-01-01T00:00:00Z",
            "url": f"{base}/1", "html_url": "https://github.com/", "author": {"login": "x"},
            "assets": [
                {"id": i, "name": name, "state": "uploaded", "url": f"{base}/assets/{i}",
                 "size": len(self.content(tag, name)), "content_type": "application/octet-stream",
                 "browser_download_url": "https://github.com/"}
                for i, (tag, name) in self.assets.items() if tag == r["tag"]
            ],
        }

    def get(self, h):
        path = re.sub(r"^https?://[^/]+", "", h.path).split("?")[0]
        prefix = f"/repos/{OWNER_REPO}/releases/"
        rest = path[len(prefix):] if path.startswith(prefix) else None
        if rest == "latest":
            return h.send(200, self.rest_release(self.releases[self.latest]))
        if rest and rest.startswith("tags/"):
            r = self.releases.get(rest[5:])
            if r and not r["draft"]:
                return h.send(200, self.rest_release(r))
            return h.send(404, {"message": "Not Found"})
        if rest and re.fullmatch(r"assets/\d+", rest) and int(rest[7:]) in self.assets:
            data = self.content(*self.assets[int(rest[7:])])
            if not self.truncate:
                return h.send(200, data, "application/octet-stream")
            h.send_response(200)
            h.send_header("Content-Length", str(len(data)))
            h.end_headers()
            h.wfile.write(data[: len(data) // 2])
            h.close_connection = True
            return None
        self.unsupported.append(f"GET {path}")
        return h.send(404, {"message": "Not Found"})

    def post(self, h, body):
        try:
            query = json.loads(body).get("query", "")
        except ValueError:
            query = ""
        if h.path.split("?")[0].endswith("/graphql"):
            if "__type" in query:
                # gh asks which fields exist before it lists releases.
                aliases = re.findall(r"(\w+)\s*:\s*__type", query) or ["__type"]
                fields = [{"name": n} for n in ("tagName", "isDraft", "isLatest", "immutable")]
                return h.send(200, {"data": {a: {"fields": fields} for a in aliases}})
            if re.search(r"\breleases\s*\(", query):
                wanted = re.search(r"nodes\s*\{([^{}]*)\}", query)
                fields = re.findall(r"\w+", wanted.group(1)) if wanted else []
                nodes = []
                for r in self.releases.values():
                    known = {
                        "name": r["tag"], "tagName": r["tag"], "isDraft": r["draft"],
                        "isPrerelease": r["prerelease"], "isLatest": r["tag"] == self.latest,
                        "immutable": False, "createdAt": "2026-01-01T00:00:00Z",
                        "publishedAt": "2026-01-01T00:00:00Z",
                    }
                    self.unsupported += [f"release field {f}" for f in fields if f not in known]
                    nodes.append({f: known[f] for f in fields if f in known})
                page = {"hasNextPage": False, "endCursor": ""}
                return h.send(200, {"data": {"repository": {"releases": {"nodes": nodes, "pageInfo": page}}}})
            if re.search(r"\brelease\s*\(", query):  # draft lookup by tag
                return h.send(200, {"data": {"repository": {"release": None}}})
        self.unsupported.append(f"POST {h.path} {query[:120]}")
        return h.send(404, {"message": "Not Found"})
