"""Shared test helpers. No test in this suite touches the network."""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.analysis.pipeline import AnalysisResult, Limits, analyze
from app.analysis.sources import DictSource
from app.analysis.tokens import CharEstimator
from app.config import Settings, get_settings
from app.db import get_session, make_engine
from app.jobs import worker
from app.main import app, provider_lookup
from app.models import Base
from tests.fake_github import FakeGitHub
from tests.fake_llm import FakeLLM
from tests.fixtures.monorepo import MONOREPO


@pytest.fixture
def monorepo() -> AnalysisResult:
    """The analysis of the fixture monorepo."""
    return analyze(DictSource(MONOREPO), CharEstimator())


@pytest.fixture
def settings() -> Settings:
    # _env_file=None: tests never read a developer's local .env file.
    return Settings(_env_file=None, database_url="sqlite://", token_estimator="chars")


@pytest.fixture
def session_factory():
    """A fresh, empty database for each test.

    In-memory SQLite by default, so the tests need nothing installed. Set
    TEST_DATABASE_URL to run the same tests against Postgres (CI does).
    """
    engine = make_engine(os.environ.get("TEST_DATABASE_URL", "sqlite://"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def client(session_factory, settings, llm):
    """The API with its database and settings swapped for the test ones."""

    def override_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[provider_lookup] = lambda: llm.lookup(settings)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub(files=dict(MONOREPO))


@pytest.fixture
def run_worker(session_factory, settings, github):
    """Returns a function that processes one queued job against the fake GitHub."""

    def run() -> bool:
        return worker.run_once(
            session_factory,
            "test-worker",
            worker.github_opener(settings, transport=github.transport),
            CharEstimator(),
            Limits(),
        )

    return run
