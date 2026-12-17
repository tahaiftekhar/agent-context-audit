"""Rate limits and request size caps."""

from sqlalchemy import text
from starlette.requests import Request

from app import ratelimit
from app.ratelimit import Rule, client_ip, hit, subject_for


def request_with(peer: str, forwarded: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


def test_forwarded_header_is_ignored_unless_a_proxy_is_trusted():
    spoofed = request_with("203.0.113.9", "1.2.3.4")
    assert client_ip(spoofed, trusted_proxy_hops=0) == "203.0.113.9"
    # One trusted proxy: it appended the real client address on the right.
    assert client_ip(request_with("10.0.0.2", "1.2.3.4, 198.51.100.7"), 1) == "198.51.100.7"
    # Two (CloudFront, then the load balancer): the client is second from the right.
    assert client_ip(request_with("10.0.0.2", "6.6.6.6, 198.51.100.7, 130.176.0.1"), 2) == (
        "198.51.100.7"
    )
    assert client_ip(request_with("10.0.0.2"), 1) == "10.0.0.2"


def test_subject_is_a_hash_and_ipv6_is_grouped_by_64():
    assert "198.51.100.7" not in subject_for("198.51.100.7", "salt")
    assert subject_for("198.51.100.7", "salt") != subject_for("198.51.100.8", "salt")
    assert subject_for("198.51.100.7", "salt") != subject_for("198.51.100.7", "other-salt")
    assert subject_for("2001:db8:1:2::1", "s") == subject_for("2001:db8:1:2:ffff::9", "s")
    assert subject_for("2001:db8:1:2::1", "s") != subject_for("2001:db8:1:3::1", "s")


def test_window_fills_then_resets(session_factory):
    rule = Rule("test", limit=2, window_seconds=60)
    with session_factory() as session:
        assert hit(session, rule, "alice", now=1000.0) is None
        assert hit(session, rule, "alice", now=1001.0) is None
        assert hit(session, rule, "alice", now=1002.0) == 18  # 1020 is the next window
        assert hit(session, rule, "bob", now=1002.0) is None  # counted separately
        assert hit(session, rule, "alice", now=1020.0) is None  # new window
        assert hit(session, Rule("off", limit=0), "alice") is None

        assert ratelimit.delete_old(session, older_than_seconds=-3600) == 3


def test_report_creation_is_limited_per_address(client, settings, session_factory):
    settings.rate_limit_reports_per_hour = 2
    settings.trusted_proxy_hops = 1

    def create(ip: str):
        return client.post(
            "/api/reports", json={"repo": "acme/shop"}, headers={"X-Forwarded-For": ip}
        )

    assert create("198.51.100.7").status_code == 202
    assert create("198.51.100.7").status_code == 200
    blocked = create("198.51.100.7")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert 0 < int(blocked.headers["retry-after"]) <= 3600
    assert create("198.51.100.8").status_code == 200  # another visitor is unaffected

    with session_factory() as session:
        rows = str(session.execute(text("SELECT * FROM rate_limit_hits")).all())
    assert "198.51.100" not in rows


def test_suggestions_have_their_own_limit(client, run_worker, settings, llm):
    settings.rate_limit_suggestions_per_hour = 1
    slug = client.post("/api/reports", json={"repo": "acme/shop"}).json()["slug"]
    run_worker()
    headers = {"X-LLM-Provider": "anthropic", "X-LLM-Api-Key": "k" * 40}
    assert client.post(f"/api/reports/{slug}/suggestions", headers=headers).status_code == 200
    assert client.post(f"/api/reports/{slug}/suggestions", headers=headers).status_code == 429
    assert len(llm.requests) == 1  # the second call never reached the provider
    assert client.get(f"/api/reports/{slug}").status_code == 200  # reading is not limited


def test_oversized_body_is_refused(client):
    response = client.post("/api/reports", json={"repo": "a/b", "padding": "x" * 20_000})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"


def test_api_responses_are_not_cacheable(client):
    response = client.get("/api/reports/doesnotexist")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
