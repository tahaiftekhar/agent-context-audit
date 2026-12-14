"""A small GitHub client: repository info, the file tree, and file contents.

Only what the analysis needs. Three API calls per report (repository, head
commit, tree) plus one download per instruction file.
"""

import base64
import time
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from app.analysis.types import SYMLINK_MODE, TreeEntry


class GitHubError(Exception):
    """A GitHub request failed. `code` and `message` are safe to show to a visitor."""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass(frozen=True)
class RepoInfo:
    owner: str
    repo: str
    default_branch: str


@dataclass(frozen=True)
class Head:
    commit_sha: str
    tree_sha: str


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        *,
        api_url: str = "https://api.github.com",
        raw_url: str = "https://raw.githubusercontent.com",
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self._api_url = api_url.rstrip("/")
        self._raw_url = raw_url.rstrip("/")
        self._api_headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            # Sent to the API host only, never to the raw-content host.
            self._api_headers["Authorization"] = f"Bearer {token}"
        # follow_redirects=False: the client only ever talks to the two hosts
        # above. `transport` lets tests answer requests without a network.
        self._http = httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": "agent-context-audit"},
        )

    def close(self) -> None:
        self._http.close()

    # --- API calls --------------------------------------------------------

    def get_repo(self, owner: str, repo: str) -> RepoInfo:
        data = self._api_json(f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}")
        # With a server token a private repository could be visible. Treat it
        # exactly like one that does not exist.
        if data.get("private") or data.get("visibility", "public") != "public":
            raise GitHubError("repo_not_found", "Repository not found, or it is not public.")
        return RepoInfo(
            owner=data["owner"]["login"],
            repo=data["name"],
            default_branch=data["default_branch"],
        )

    def get_head(self, info: RepoInfo) -> Head:
        data = self._api_json(
            f"/repos/{quote(info.owner, safe='')}/{quote(info.repo, safe='')}"
            f"/commits/{quote(info.default_branch, safe='')}"
        )
        return Head(commit_sha=data["sha"], tree_sha=data["commit"]["tree"]["sha"])

    def get_tree(self, info: RepoInfo, tree_sha: str) -> list[TreeEntry]:
        data = self._api_json(
            f"/repos/{quote(info.owner, safe='')}/{quote(info.repo, safe='')}"
            f"/git/trees/{quote(tree_sha, safe='')}",
            params={"recursive": "1"},
        )
        if data.get("truncated"):
            raise GitHubError(
                "repo_too_large",
                "This repository has too many files for GitHub to list in one request.",
            )
        return [
            TreeEntry(
                path=item["path"],
                type=item["type"],
                mode=item["mode"],
                sha=item["sha"],
                size=item.get("size"),
            )
            for item in data.get("tree", [])
        ]

    def read_blob(self, info: RepoInfo, sha: str) -> bytes:
        """Read a file by its Git id. Used for symlinks, whose content is a path."""
        data = self._api_json(
            f"/repos/{quote(info.owner, safe='')}/{quote(info.repo, safe='')}"
            f"/git/blobs/{quote(sha, safe='')}"
        )
        return base64.b64decode(data.get("content", ""))

    def read_raw(self, info: RepoInfo, commit_sha: str, path: str, max_bytes: int) -> bytes:
        """Download one file at an exact commit, refusing to read past `max_bytes`."""
        url = (
            f"{self._raw_url}/{quote(info.owner, safe='')}/{quote(info.repo, safe='')}"
            f"/{quote(commit_sha, safe='')}/{quote(path, safe='/')}"
        )
        try:
            # stream=True downloads in chunks, so an unexpectedly large file is
            # abandoned instead of being loaded into memory.
            with self._http.stream("GET", url) as response:
                self._raise_for_status(response)
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise GitHubError("file_too_large", f"`{path}` is larger than the limit.")
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as error:
            raise GitHubError(
                "github_unavailable", "GitHub could not be reached.", retryable=True
            ) from error

    # --- helpers ----------------------------------------------------------

    def _api_json(self, path: str, params: dict | None = None) -> dict:
        try:
            response = self._http.get(
                self._api_url + path, params=params, headers=self._api_headers
            )
        except httpx.HTTPError as error:
            raise GitHubError(
                "github_unavailable", "GitHub could not be reached.", retryable=True
            ) from error
        self._raise_for_status(response)
        return response.json()

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        status = response.status_code
        if status == 200:
            return
        if status in (301, 302, 307, 308):
            raise GitHubError("repo_moved", "This repository was renamed or moved.")
        if status == 404:
            raise GitHubError("repo_not_found", "Repository not found, or it is not public.")
        if status == 409:
            raise GitHubError("repo_empty", "This repository is empty.")
        rate_limited = (
            status == 429
            or response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
        )
        if status in (403, 429) and rate_limited:
            raise GitHubError(
                "github_rate_limited",
                "GitHub's rate limit was reached. Try again in a few minutes.",
                retryable=True,
            )
        if status >= 500:
            raise GitHubError(
                "github_unavailable", "GitHub returned an error. Try again.", retryable=True
            )
        raise GitHubError("github_error", f"GitHub refused the request (HTTP {status}).")


class GitHubRepoSource:
    """A repository at one commit, in the shape the analysis expects (a RepoSource)."""

    def __init__(
        self,
        client: GitHubClient,
        info: RepoInfo,
        head: Head,
        *,
        max_file_bytes: int,
        deadline: float | None = None,
    ):
        self._client = client
        self._info = info
        self._head = head
        self._max_file_bytes = max_file_bytes
        self._deadline = deadline  # a time.monotonic() value
        self._modes: dict[str, tuple[str, str]] = {}

    def tree(self) -> list[TreeEntry]:
        entries = self._client.get_tree(self._info, self._head.tree_sha)
        self._modes = {e.path: (e.mode, e.sha) for e in entries}
        return entries

    def read(self, path: str) -> bytes:
        if self._deadline is not None and time.monotonic() > self._deadline:
            raise GitHubError("analysis_timeout", "The analysis took too long and was stopped.")
        mode, sha = self._modes.get(path, ("", ""))
        if mode == SYMLINK_MODE:
            return self._client.read_blob(self._info, sha)
        return self._client.read_raw(self._info, self._head.commit_sha, path, self._max_file_bytes)
