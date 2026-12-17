import { type FormEvent, useState } from "react";
import { ApiError, createSuggestion, type Provider, type Suggestion, type Weights } from "../api";
import { folderName, tokens } from "../format";

const KEY_HINTS: Record<Provider, string> = {
  anthropic: "Anthropic API key",
  openai: "OpenAI API key",
};

export function SuggestionPanel({ slug }: { slug: string }) {
  const [provider, setProvider] = useState<Provider>("anthropic");
  // The key lives in this component's memory only. It is not written to
  // localStorage, a cookie, or the URL, and it is cleared after use.
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suggestion, setSuggestion] = useState<Suggestion | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || apiKey.trim().length < 20) return;
    setBusy(true);
    setError(null);
    try {
      setSuggestion(await createSuggestion(slug, provider, apiKey.trim()));
      setApiKey("");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <p className="muted">
        An LLM reads the instruction files above and proposes how to split them per package. It
        runs on your own API key and your provider bills you for the call. The key is sent with
        this one request, used once, and never stored or logged. The proposal is not saved either:
        it is gone when you leave this page.
      </p>
      <form className="key-form" onSubmit={submit}>
        <label>
          <span>Provider</span>
          <select value={provider} onChange={(e) => setProvider(e.target.value as Provider)} disabled={busy}>
            <option value="anthropic">Anthropic</option>
            <option value="openai">OpenAI</option>
          </select>
        </label>
        <label className="grow">
          <span>{KEY_HINTS[provider]}</span>
          <input
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            maxLength={300}
            disabled={busy}
          />
        </label>
        <button type="submit" className="primary" disabled={busy || apiKey.trim().length < 20}>
          {busy ? "Asking the model…" : "Propose a split"}
        </button>
      </form>
      {busy && <p className="muted small">This can take a minute or two.</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {suggestion && <SuggestionView suggestion={suggestion} />}
    </>
  );
}

function SuggestionView({ suggestion }: { suggestion: Suggestion }) {
  const changed = suggestion.folders.filter(
    (f) => f.before?.claude !== f.after?.claude || f.before?.codex !== f.after?.codex,
  );
  return (
    <div className="suggestion">
      <div className="card">
        <div className="muted small">
          Proposal from {suggestion.provider} ({suggestion.model}). Nothing has been changed in
          the repository. Review it before using any of it.
        </div>
        <p>{suggestion.summary}</p>
        {suggestion.notes.length > 0 && (
          <ul className="plain">
            {suggestion.notes.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        )}
      </div>

      {suggestion.files.length === 0 ? (
        <div className="card">The model proposed no changes.</div>
      ) : (
        <>
          {changed.length > 0 && (
            <>
              <h3>Estimated tokens loaded, before and after</h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Folder</th>
                      <th className="num">Claude Code</th>
                      <th className="num">Codex</th>
                    </tr>
                  </thead>
                  <tbody>
                    {changed.map((folder) => (
                      <tr key={folder.path}>
                        <td>
                          <code>{folderName(folder.path)}</code>
                        </td>
                        <td className="num">
                          <Change before={folder.before} after={folder.after} agent="claude" />
                        </td>
                        <td className="num">
                          <Change before={folder.before} after={folder.after} agent="codex" />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          <h3>Proposed files</h3>
          {suggestion.files.map((file) => (
            <details key={file.path} className="card proposed">
              <summary>
                <span className={`action ${file.action}`}>{file.action}</span>
                <code>{file.path}</code>
                {file.action !== "delete" && (
                  <span className="muted small">{tokens(file.est_tokens)} tokens</span>
                )}
              </summary>
              <p className="muted">{file.rationale}</p>
              {/* Model output is shown as plain text, never as HTML. */}
              {file.action !== "delete" && <pre>{file.content}</pre>}
            </details>
          ))}
        </>
      )}

      {suggestion.rejected.length > 0 && (
        <div className="card">
          <strong>Left out</strong>
          <p className="muted small">
            The model also proposed these, and the server's checks rejected them:
          </p>
          <ul className="plain">
            {suggestion.rejected.map((item, index) => (
              <li key={index}>
                <code>{item.path}</code>: {item.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Change({ before, after, agent }: { before: Weights; after: Weights; agent: "claude" | "codex" }) {
  const from = before?.[agent] ?? 0;
  const to = after?.[agent] ?? 0;
  if (from === to) return <span className="muted">{tokens(from)}</span>;
  return (
    <span>
      <span className="muted">{tokens(from)}</span> → <strong className={to < from ? "good" : "bad"}>{tokens(to)}</strong>
    </span>
  );
}
