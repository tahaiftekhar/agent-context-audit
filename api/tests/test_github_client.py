import pytest

from app.github.client import GitHubClient, GitHubError, GitHubRepoSource
from tests.fake_github import COMMIT_SHA, TREE_SHA, FakeGitHub


def make(fake: FakeGitHub, token: str | None = None) -> GitHubClient:
    return GitHubClient(token, transport=fake.transport)


def test_reads_repo_head_tree_and_file():
    fake = FakeGitHub(files={"CLAUDE.md": "hello", "src/a.py": "x = 1\n"})
    client = make(fake)
    info = client.get_repo("acme", "shop")
    assert (info.owner, info.repo, info.default_branch) == ("Acme", "Shop", "main")
    head = client.get_head(info)
    assert (head.commit_sha, head.tree_sha) == (COMMIT_SHA, TREE_SHA)
    assert sorted(e.path for e in client.get_tree(info, head.tree_sha)) == ["CLAUDE.md", "src/a.py"]
    assert client.read_raw(info, head.commit_sha, "CLAUDE.md", max_bytes=100) == b"hello"


def test_private_repository_looks_like_a_missing_one():
    with pytest.raises(GitHubError) as error:
        make(FakeGitHub(files={}, private=True)).get_repo("acme", "shop")
    assert error.value.code == "repo_not_found"
    with pytest.raises(GitHubError) as error:
        make(FakeGitHub(files={})).get_repo("acme", "other")
    assert error.value.code == "repo_not_found"


def test_rate_limit_is_retryable():
    fake = FakeGitHub(files={}, failures={"/repos": (403, {"x-ratelimit-remaining": "0"})})
    with pytest.raises(GitHubError) as error:
        make(fake).get_repo("acme", "shop")
    assert error.value.code == "github_rate_limited"
    assert error.value.retryable


def test_server_error_is_retryable_and_redirect_is_not_followed():
    with pytest.raises(GitHubError) as error:
        make(FakeGitHub(files={}, failures={"/repos": (502, {})})).get_repo("acme", "shop")
    assert error.value.retryable
    moved = FakeGitHub(files={}, failures={"/repos": (301, {"location": "https://evil.example/"})})
    with pytest.raises(GitHubError) as error:
        make(moved).get_repo("acme", "shop")
    assert error.value.code == "repo_moved"
    assert len(moved.requests) == 1  # the redirect target was never requested


def test_truncated_tree_is_refused():
    fake = FakeGitHub(files={"CLAUDE.md": "x"}, truncated=True)
    client = make(fake)
    info = client.get_repo("acme", "shop")
    with pytest.raises(GitHubError) as error:
        client.get_tree(info, TREE_SHA)
    assert error.value.code == "repo_too_large"


def test_download_stops_at_the_size_cap():
    fake = FakeGitHub(files={"CLAUDE.md": "x" * 5000})
    client = make(fake)
    info = client.get_repo("acme", "shop")
    with pytest.raises(GitHubError) as error:
        client.read_raw(info, COMMIT_SHA, "CLAUDE.md", max_bytes=1000)
    assert error.value.code == "file_too_large"


def test_server_token_goes_to_the_api_host_only():
    fake = FakeGitHub(files={"CLAUDE.md": "hello"})
    client = make(fake, token="server-token-for-test")
    info = client.get_repo("acme", "shop")
    client.read_raw(info, COMMIT_SHA, "CLAUDE.md", max_bytes=100)
    by_host = {r.url.host: r.headers.get("authorization") for r in fake.requests}
    assert by_host == {
        "api.github.com": "Bearer server-token-for-test",
        "raw.githubusercontent.com": None,
    }


def test_symlink_content_is_read_through_the_blob_api():
    fake = FakeGitHub(files={"AGENTS.md": "shared"}, symlinks={"CLAUDE.md": "AGENTS.md"})
    client = make(fake)
    info = client.get_repo("acme", "shop")
    source = GitHubRepoSource(client, info, client.get_head(info), max_file_bytes=1000)
    source.tree()
    assert source.read("CLAUDE.md") == b"AGENTS.md"
    assert source.read("AGENTS.md") == b"shared"
