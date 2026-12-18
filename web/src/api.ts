// Types mirror the JSON the API returns (see api/app/schemas.py).

export type LoadedFile = {
  path: string;
  via: "walk" | "rule" | "import";
  est_tokens: number;
  chars: number;
  lines: number;
};

export type ConditionalRule = { path: string; globs: string[]; est_tokens: number };

export type Folder = {
  path: string;
  claude: {
    source: "claude_md" | "agents_md" | "none";
    files: LoadedFile[];
    conditional_rules: ConditionalRule[];
    est_tokens: number;
    chars: number;
    lines: number;
    conditional_est_tokens: number;
  };
  codex: { files: LoadedFile[]; est_tokens: number; total_bytes: number; over_cap: boolean };
};

export type Severity = "info" | "warning" | "high";

export type Finding = {
  code: string;
  severity: Severity;
  message: string;
  paths: string[];
  detail: Record<string, unknown>;
};

export type ImportRef = { raw: string; target: string | null; status: string };

export type ReportFile = {
  id: number;
  path: string;
  kind: string;
  size_bytes: number;
  char_count: number;
  line_count: number;
  est_tokens: number;
  effective_chars: number;
  effective_est_tokens: number;
  rule_paths: string[] | null;
  imports: ImportRef[];
  symlink_target: string | null;
};

export type Report = {
  slug: string;
  status: "queued" | "running" | "succeeded" | "failed";
  owner: string;
  repo: string;
  ref: string | null;
  commit_sha: string | null;
  estimator: string;
  created_at: string;
  completed_at: string | null;
  error: { code: string; message: string } | null;
  summary: {
    file_count: number;
    instruction_file_count: number;
    total_bytes: number;
    total_est_tokens: number;
    heaviest_folder: string | null;
    heaviest_folder_est_tokens: number;
    finding_count: number;
  } | null;
  folders: Folder[] | null;
  findings: Finding[] | null;
  files: ReportFile[];
  not_counted: string[];
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError(0, "network_error", "Could not reach the server.");
  }
  const body = await response.json().catch(() => null);
  // The suggestion endpoint starts its response before the result is known, so
  // it can report a failure in the body of a 200. Treat that as an error too.
  if (!response.ok || body?.error) {
    const error = body?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ?? `Request failed (${response.status}).`,
    );
  }
  return body as T;
}

export function createReport(repo: string): Promise<Report> {
  return request<Report>("/api/reports", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repo }),
  });
}

export function getReport(slug: string): Promise<Report> {
  return request<Report>(`/api/reports/${encodeURIComponent(slug)}`);
}

export function getFileContent(slug: string, fileId: number): Promise<{ path: string; content: string }> {
  return request(`/api/reports/${encodeURIComponent(slug)}/files/${fileId}`);
}

export type ProposedFile = {
  path: string;
  action: "create" | "update" | "delete";
  content: string;
  rationale: string;
  est_tokens: number;
};

export type Weights = { claude: number; codex: number } | null;

export type Suggestion = {
  provider: string;
  model: string;
  estimator: string;
  summary: string;
  notes: string[];
  files: ProposedFile[];
  rejected: { path: string; reason: string }[];
  folders: { path: string; before: Weights; after: Weights }[];
};

export type Provider = "anthropic" | "openai";

/**
 * Ask for a split proposal. The key travels in a request header, never in the
 * URL or the body, and this function does not keep it.
 */
export function createSuggestion(slug: string, provider: Provider, apiKey: string): Promise<Suggestion> {
  return request<Suggestion>(`/api/reports/${encodeURIComponent(slug)}/suggestions`, {
    method: "POST",
    headers: { "X-LLM-Provider": provider, "X-LLM-Api-Key": apiKey },
  });
}
