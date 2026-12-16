import { type FormEvent, useState } from "react";
import { ApiError, createReport } from "../api";
import { navigate } from "../router";

const EXAMPLES = ["anthropics/claude-code", "openai/codex", "vercel/next.js"];

export function Home() {
  const [repo, setRepo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!repo.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const report = await createReport(repo.trim());
      navigate(`/r/${report.slug}`);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <>
      <section className="hero">
        <h1>Audit the instructions your coding agent loads</h1>
        <p>
          Paste a public GitHub repository. The audit finds its <code>CLAUDE.md</code> and{" "}
          <code>AGENTS.md</code> files, including nested ones and the files they import, and shows
          how much context an agent loads when it works in each folder.
        </p>
        <form className="repo-form" onSubmit={submit}>
          <label htmlFor="repo" className="visually-hidden">
            GitHub repository
          </label>
          <input
            id="repo"
            type="text"
            value={repo}
            onChange={(event) => setRepo(event.target.value)}
            placeholder="owner/repository or https://github.com/owner/repository"
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            maxLength={300}
          />
          <button type="submit" disabled={busy || !repo.trim()}>
            {busy ? "Starting…" : "Audit"}
          </button>
        </form>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <p className="examples">
          Try:{" "}
          {EXAMPLES.map((example) => (
            <button key={example} type="button" className="link" onClick={() => setRepo(example)}>
              {example}
            </button>
          ))}
        </p>
      </section>

      <section className="explain">
        <div>
          <h2>Free, no key</h2>
          <ul>
            <li>Every instruction file, with size and estimated tokens</li>
            <li>Context weight per folder, for Claude Code and for Codex</li>
            <li>Findings: very large files, duplicated sections, package-specific text in the root file</li>
          </ul>
        </div>
        <div>
          <h2>With your own key</h2>
          <ul>
            <li>An LLM proposes a per-package split of the instruction files</li>
            <li>Your key is used for that one request and is never stored or logged</li>
            <li>The result is a proposal to read. Nothing is written to any repository</li>
          </ul>
        </div>
      </section>
    </>
  );
}
