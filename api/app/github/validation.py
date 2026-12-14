"""Turn what a visitor typed into a validated (owner, repo) pair.

The server never fetches a URL a visitor supplied. It only extracts two names
from the input, checks them against strict patterns, and later builds its own
URLs to api.github.com from those names. That rules out tricking the server
into calling some other host.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_INPUT_LENGTH = 300

# GitHub user and organisation names: letters, digits and single hyphens, not
# at the start or end, at most 39 characters.
_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
# Repository names: letters, digits, dot, underscore, hyphen, at most 100.
_REPO = re.compile(r"[A-Za-z0-9._-]{1,100}")
_ALLOWED_HOSTS = {"github.com", "www.github.com"}


class InvalidRepo(ValueError):
    pass


@dataclass(frozen=True)
class RepoRef:
    owner: str
    repo: str

    @property
    def key(self) -> str:
        """Lower-case "owner/repo". GitHub treats names case-insensitively."""
        return f"{self.owner}/{self.repo}".lower()


def parse_repo_input(value: str) -> RepoRef:
    """Accept `owner/repo` or a github.com URL. Raise InvalidRepo for anything else."""
    text = value.strip()
    if not text or len(text) > MAX_INPUT_LENGTH:
        raise InvalidRepo("Enter a repository as owner/name or a github.com URL.")

    if "://" in text or text.lower().startswith(("github.com/", "www.github.com/")):
        if "://" not in text:
            text = "https://" + text
        parts = urlsplit(text)
        # hostname is what a browser would connect to, so "github.com@evil.example"
        # and "github.com.evil.example" are both rejected here.
        if (
            parts.scheme not in ("http", "https")
            or parts.hostname not in _ALLOWED_HOSTS
            or parts.username is not None
            or parts.port not in (None, 443)
        ):
            raise InvalidRepo("Only github.com repositories are supported.")
        path = parts.path
    else:
        path = text

    segments = [s for s in path.split("/") if s]
    if len(segments) < 2:
        raise InvalidRepo("Enter a repository as owner/name or a github.com URL.")
    if "://" not in text and len(segments) != 2:
        raise InvalidRepo("Enter a repository as owner/name or a github.com URL.")
    owner, repo = segments[0], segments[1]
    if repo.endswith(".git"):
        repo = repo[: -len(".git")]

    # fullmatch: the whole string must fit the pattern, not just a part of it.
    if not _OWNER.fullmatch(owner) or not _REPO.fullmatch(repo) or repo in (".", ".."):
        raise InvalidRepo("That does not look like a GitHub repository name.")
    return RepoRef(owner=owner, repo=repo)
