import pytest

from app.github.validation import InvalidRepo, parse_repo_input


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("octocat/Hello-World", ("octocat", "Hello-World")),
        ("  octocat/hello.world  ", ("octocat", "hello.world")),
        ("https://github.com/octocat/Hello-World", ("octocat", "Hello-World")),
        ("https://github.com/octocat/Hello-World.git", ("octocat", "Hello-World")),
        ("https://github.com/octocat/Hello-World/tree/main/docs", ("octocat", "Hello-World")),
        ("github.com/octocat/Hello-World/", ("octocat", "Hello-World")),
        ("https://www.github.com/a/b", ("a", "b")),
    ],
)
def test_accepts_owner_repo_and_github_urls(text, expected):
    ref = parse_repo_input(text)
    assert (ref.owner, ref.repo) == expected


def test_key_is_lower_case():
    assert parse_repo_input("OctoCat/Hello-World").key == "octocat/hello-world"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "octocat",
        "octocat/",
        "a/b/c",
        "-bad/repo",
        "bad-/repo",
        "double--hyphen/repo",
        "owner/re po",
        "owner/..",
        "owner/repo?x=1",
        "x" * 40 + "/repo",
        "owner/" + "r" * 101,
        "https://gitlab.com/owner/repo",
        "https://github.com.evil.example/owner/repo",
        "https://github.com@evil.example/owner/repo",
        "https://user:pw@github.com/owner/repo",
        "https://github.com:8080/owner/repo",
        "ftp://github.com/owner/repo",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "owner/repo\nHost: evil.example",
        "o/" + "r" * 400,
    ],
)
def test_rejects_everything_else(text):
    with pytest.raises(InvalidRepo):
        parse_repo_input(text)
