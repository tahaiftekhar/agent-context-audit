"""The API and the worker together, end to end, against the fake GitHub."""

from app.models import Job, Report


def create(client, repo: str = "acme/shop"):
    return client.post("/api/reports", json={"repo": repo})


def test_health(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ok"}


def test_report_lifecycle(client, run_worker):
    response = create(client)
    assert response.status_code == 202
    slug = response.json()["slug"]
    assert response.json()["status"] == "queued"
    assert client.get(f"/api/reports/{slug}").json()["folders"] is None

    assert run_worker() is True
    report = client.get(f"/api/reports/{slug}").json()
    assert report["status"] == "succeeded"
    assert (report["owner"], report["repo"], report["ref"]) == ("Acme", "Shop", "main")
    assert report["commit_sha"] == "c" * 40
    assert report["estimator"] == "chars/4"
    assert [f["path"] for f in report["folders"]] == ["", "api", "web"]
    assert {f["code"] for f in report["findings"]} >= {"duplicate_section", "agents_md_shadowed"}
    assert report["summary"]["instruction_file_count"] == 6
    assert "content" not in report["files"][0]
    assert report["not_counted"]

    file_id = next(f["id"] for f in report["files"] if f["path"] == "api/CLAUDE.md")
    content = client.get(f"/api/reports/{slug}/files/{file_id}").json()
    assert content["content"].startswith("# API package")
    assert run_worker() is False  # nothing left in the queue


def test_same_repository_within_the_window_reuses_the_report(client, session_factory):
    first = create(client, "acme/shop")
    second = create(client, "https://github.com/ACME/Shop")
    assert second.status_code == 200
    assert second.json()["slug"] == first.json()["slug"]
    with session_factory() as session:
        assert session.query(Report).count() == 1
        assert session.query(Job).count() == 1


def test_invalid_input_is_rejected_before_anything_is_stored(client, session_factory):
    for repo in ["not a repo", "https://gitlab.com/a/b", "a/b/c"]:
        response = create(client, repo)
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_repo"
    assert client.post("/api/reports", json={}).status_code == 422
    assert client.post("/api/reports", json={"repo": "x" * 400}).status_code == 422
    with session_factory() as session:
        assert session.query(Report).count() == 0


def test_unknown_and_malformed_slugs(client):
    response = client.get("/api/reports/doesnotexist")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "report_not_found", "message": "No report with that link exists."}
    }
    assert client.get("/api/reports/bad!slug").status_code == 422


def test_missing_repository_fails_the_report_with_a_clear_message(client, run_worker, github):
    github.repo = "SomethingElse"
    slug = create(client).json()["slug"]
    run_worker()
    report = client.get(f"/api/reports/{slug}").json()
    assert report["status"] == "failed"
    assert report["error"]["code"] == "repo_not_found"
    # A failed report is not reused: asking again starts a new one.
    assert create(client).json()["slug"] != slug


def test_rate_limited_job_is_retried_later(client, run_worker, github, session_factory):
    github.failures["/repos"] = (403, {"x-ratelimit-remaining": "0"})
    slug = create(client).json()["slug"]
    run_worker()
    assert client.get(f"/api/reports/{slug}").json()["status"] == "queued"
    with session_factory() as session:
        job = session.query(Job).one()
        assert (job.status, job.attempts, job.last_error) == ("queued", 1, "github_rate_limited")
    assert run_worker() is False  # waiting for run_after


def test_file_from_another_report_is_not_readable(client, run_worker, github):
    slug_a = create(client, "acme/shop").json()["slug"]
    run_worker()
    github.repo = "Other"
    slug_b = create(client, "acme/other").json()["slug"]
    run_worker()
    file_id = client.get(f"/api/reports/{slug_a}").json()["files"][0]["id"]
    assert client.get(f"/api/reports/{slug_b}/files/{file_id}").status_code == 404
