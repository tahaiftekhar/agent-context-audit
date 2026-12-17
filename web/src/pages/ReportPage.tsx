import { useEffect, useState } from "react";
import { ApiError, getReport, type Report } from "../api";
import { FileList } from "../components/FileList";
import { Findings } from "../components/Findings";
import { FolderTable } from "../components/FolderTable";
import { SuggestionPanel } from "../components/SuggestionPanel";
import { folderName, number, tokens } from "../format";

const POLL_MS = 1500;

export function ReportPage({ slug }: { slug: string }) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Load the report, then keep asking until the worker has finished it.
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;

    async function load() {
      try {
        const next = await getReport(slug);
        if (cancelled) return;
        setReport(next);
        if (next.status === "queued" || next.status === "running") {
          timer = window.setTimeout(load, POLL_MS);
        }
      } catch (caught) {
        if (!cancelled) setError(caught instanceof ApiError ? caught.message : "Something went wrong.");
      }
    }

    load();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [slug]);

  if (error) {
    return (
      <p className="error" role="alert">
        {error}
      </p>
    );
  }
  if (!report) return <p className="muted">Loading…</p>;

  const repoUrl = `https://github.com/${report.owner}/${report.repo}`;
  const title = (
    <h1 className="report-title">
      <a href={repoUrl} target="_blank" rel="noreferrer">
        {report.owner}/{report.repo}
      </a>
    </h1>
  );

  if (report.status === "queued" || report.status === "running") {
    return (
      <>
        {title}
        <div className="card progress" role="status">
          <span className="spinner" aria-hidden="true" />
          {report.status === "queued" ? "Waiting for a worker…" : "Reading instruction files from GitHub…"}
        </div>
      </>
    );
  }

  if (report.status === "failed") {
    return (
      <>
        {title}
        <div className="card error" role="alert">
          <strong>This repository could not be audited.</strong>
          <p>{report.error?.message}</p>
        </div>
      </>
    );
  }

  const summary = report.summary!;
  const folders = report.folders ?? [];
  const findings = report.findings ?? [];
  const commit = report.commit_sha?.slice(0, 7);

  return (
    <>
      {title}
      <p className="muted report-meta">
        Branch <code>{report.ref}</code> at commit{" "}
        <a href={`${repoUrl}/tree/${report.commit_sha}`} target="_blank" rel="noreferrer">
          <code>{commit}</code>
        </a>
        . <ShareButton />
      </p>

      <p className="estimate-note">
        Token numbers are <strong>estimates</strong> (tokenizer: <code>{report.estimator}</code>).
        Real counts depend on the model. Current Claude models count noticeably higher than this
        tokenizer for the same text.
      </p>

      <div className="stats">
        <Stat label="Instruction files" value={number(summary.instruction_file_count)} />
        <Stat
          label="Heaviest folder"
          value={tokens(summary.heaviest_folder_est_tokens)}
          hint={`est. tokens in ${folderName(summary.heaviest_folder ?? "")}`}
        />
        <Stat label="Findings" value={number(findings.length)} />
      </div>

      {summary.instruction_file_count === 0 ? (
        <div className="card">
          No <code>CLAUDE.md</code>, <code>AGENTS.md</code> or <code>.claude/rules</code> files were
          found on the default branch.
        </div>
      ) : (
        <>
          <section>
            <h2>Context per folder</h2>
            <p className="muted">
              What an agent loads when a session starts in each folder: the instruction files from
              the repository root down to that folder, plus everything they import.
            </p>
            <FolderTable folders={folders} />
          </section>

          <section>
            <h2>Findings</h2>
            <Findings findings={findings} />
          </section>

          <section>
            <h2>Files</h2>
            <FileList slug={report.slug} files={report.files} />
          </section>

          <section>
            <h2>Propose a split</h2>
            <SuggestionPanel slug={report.slug} />
          </section>
        </>
      )}

      <section>
        <h2>Not counted</h2>
        <p className="muted">These also load into an agent's context, but are not part of a repository:</p>
        <ul className="plain">
          {report.not_counted.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>
    </>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="card stat">
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

function ShareButton() {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="link"
      onClick={async () => {
        await navigator.clipboard.writeText(window.location.href);
        setCopied(true);
        window.setTimeout(() => setCopied(false), 2000);
      }}
    >
      {copied ? "Link copied" : "Copy share link"}
    </button>
  );
}
