"""The whole app with no network and no Docker, for UI work and screenshots.

    uv run python -m tests.demo_server          # API on http://localhost:8010
    API_PROXY_TARGET=http://localhost:8010 npm run dev   # in web/

It uses an in-memory SQLite database, the fake GitHub (every repository name
returns the fixture monorepo) and the fake LLM (any key returns the canned
proposal). Nothing here is reachable from the real app: it lives under tests/,
which is not copied into the Docker image.
"""

import threading
import time

import uvicorn
from sqlalchemy.orm import sessionmaker

from app.analysis.pipeline import Limits
from app.analysis.tokens import get_estimator
from app.config import Settings, get_settings
from app.db import get_session, make_engine
from app.jobs import worker
from app.main import app, provider_lookup
from app.models import Base
from tests.fake_github import FakeGitHub
from tests.fake_llm import FakeLLM
from tests.fixtures.monorepo import MONOREPO


def main() -> None:
    settings = Settings(_env_file=None, database_url="sqlite://")
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    llm = FakeLLM()

    def override_session():
        with factory() as session:
            yield session

    def open_repo(owner: str, repo: str) -> worker.Snapshot:
        # Whatever was asked for, answer with the fixture under that name.
        github = FakeGitHub(files=dict(MONOREPO), owner=owner, repo=repo)
        return worker.github_opener(settings, transport=github.transport)(owner, repo)

    def work() -> None:
        estimator = get_estimator(settings.token_estimator)
        while True:
            if not worker.run_once(factory, "demo", open_repo, estimator, Limits()):
                time.sleep(0.3)

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[provider_lookup] = lambda: llm.lookup(settings)
    threading.Thread(target=work, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8010, log_level="warning")


if __name__ == "__main__":
    main()
