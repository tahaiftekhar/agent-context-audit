"""Shared test helpers. No test in this suite touches the network."""

import pytest

from app.analysis.pipeline import AnalysisResult, analyze
from app.analysis.sources import DictSource
from app.analysis.tokens import CharEstimator
from tests.fixtures.monorepo import MONOREPO


@pytest.fixture
def monorepo() -> AnalysisResult:
    """The analysis of the fixture monorepo."""
    return analyze(DictSource(MONOREPO), CharEstimator())
