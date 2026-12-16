import { useState } from "react";
import { getFileContent, type ReportFile } from "../api";
import { KIND_LABELS, number, tokens } from "../format";

export function FileList({ slug, files }: { slug: string; files: ReportFile[] }) {
  const [open, setOpen] = useState<{ path: string; content: string } | null>(null);
  const [loadingId, setLoadingId] = useState<number | null>(null);

  async function show(file: ReportFile) {
    if (open?.path === file.path) {
      setOpen(null);
      return;
    }
    setLoadingId(file.id);
    try {
      setOpen(await getFileContent(slug, file.id));
    } finally {
      setLoadingId(null);
    }
  }

  return (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Path</th>
              <th>Kind</th>
              <th className="num">Lines</th>
              <th className="num">Bytes</th>
              <th className="num">Est. tokens</th>
            </tr>
          </thead>
          <tbody>
            {files.map((file) => (
              <tr key={file.id} className={open?.path === file.path ? "selected" : undefined}>
                <td>
                  <button type="button" className="link" onClick={() => show(file)}>
                    <code>{file.path}</code>
                  </button>
                  {loadingId === file.id && <span className="muted small"> loading…</span>}
                  {file.symlink_target && (
                    <span className="muted small"> → {file.symlink_target}</span>
                  )}
                </td>
                <td>{KIND_LABELS[file.kind] ?? file.kind}</td>
                <td className="num">{number(file.line_count)}</td>
                <td className="num">{number(file.size_bytes)}</td>
                <td className="num">{tokens(file.est_tokens)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && (
        <div className="card file-view">
          <div className="file-view-header">
            <code>{open.path}</code>
            <button type="button" className="link" onClick={() => setOpen(null)}>
              Close
            </button>
          </div>
          {/* Rendered as plain text on purpose: repository content is never treated as HTML. */}
          <pre>{open.content}</pre>
        </div>
      )}
    </>
  );
}
