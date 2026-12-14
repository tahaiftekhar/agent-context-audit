"""Analyse a folder on disk and print the result.

    uv run python -m app.analysis.cli path/to/repo

Useful for trying the rules without the database, the worker, or GitHub.
"""

import sys

from app.analysis.pipeline import analyze
from app.analysis.sources import LocalDirSource
from app.analysis.tokens import CharEstimator


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    estimator = CharEstimator()
    result = analyze(LocalDirSource(argv[1]), estimator)

    print(f"Token numbers are estimates ({estimator.name}).\n")
    print(f"{'folder':<24} {'Claude Code':>12} {'Codex':>8}  files loaded by Claude Code")
    for folder in result.folders:
        files = ", ".join(f.path for f in folder.claude.files) or "-"
        name = folder.path or "(root)"
        print(f"{name:<24} {folder.claude.est_tokens:>12,} {folder.codex.est_tokens:>8,}  {files}")
        for rule in folder.claude.conditional_rules:
            extra = f"+{rule.est_tokens:,}"
            print(f"{'':<24} {extra:>12} {'':>8}  if matching: {rule.path}")

    print(f"\n{len(result.findings)} finding(s)")
    for finding in result.findings:
        print(f"  [{finding.severity}] {finding.code}: {finding.message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
