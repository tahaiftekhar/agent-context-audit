"""A pretend GitHub, for tests.

`httpx.MockTransport` lets a test supply a function that answers requests. The
client code runs unchanged, but nothing leaves the process.
"""

import base64
from dataclasses import dataclass, field

import httpx

from app.analysis.sources import DictSource

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
COMMIT_SHA = "c" * 40
TREE_SHA = "d" * 40


@dataclass
class FakeGitHub:
    files: dict[str, str]
    owner: str = "Acme"
    repo: str = "Shop"
    private: bool = False
    truncated: bool = False
    symlinks: dict[str, str] = field(default_factory=dict)
    # path prefix -> (status, headers): makes matching requests fail that way.
    failures: dict[str, tuple[int, dict]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        for prefix, (status, headers) in self.failures.items():
            if path.startswith(prefix):
                return httpx.Response(status, headers=headers, json={"message": "nope"})

        source = DictSource(self.files, self.symlinks)
        base = f"/repos/{self.owner}/{self.repo}".lower()
        if request.url.host == "api.github.com":
            lowered = path.lower()
            if lowered == base:
                return httpx.Response(
                    200,
                    json={
                        "name": self.repo,
                        "owner": {"login": self.owner},
                        "default_branch": "main",
                        "private": self.private,
                        "visibility": "private" if self.private else "public",
                    },
                )
            if lowered == f"{base}/commits/main":
                return httpx.Response(
                    200, json={"sha": COMMIT_SHA, "commit": {"tree": {"sha": TREE_SHA}}}
                )
            if lowered == f"{base}/git/trees/{TREE_SHA}":
                tree = [
                    {"path": e.path, "type": e.type, "mode": e.mode, "sha": e.sha, "size": e.size}
                    for e in source.tree()
                ]
                return httpx.Response(200, json={"tree": tree, "truncated": self.truncated})
            if lowered.startswith(f"{base}/git/blobs/"):
                sha = path.rsplit("/", 1)[-1]
                for entry in source.tree():
                    if entry.sha == sha:
                        content = base64.b64encode(source.read(entry.path)).decode()
                        return httpx.Response(200, json={"content": content, "encoding": "base64"})
            return httpx.Response(404, json={"message": "Not Found"})

        if request.url.host == "raw.githubusercontent.com":
            prefix = f"/{self.owner}/{self.repo}/{COMMIT_SHA}/"
            if path.startswith(prefix) and path[len(prefix) :] in self.files:
                return httpx.Response(200, content=self.files[path[len(prefix) :]].encode())
            return httpx.Response(404, text="404: Not Found")

        raise AssertionError(f"unexpected host in test: {request.url.host}")
