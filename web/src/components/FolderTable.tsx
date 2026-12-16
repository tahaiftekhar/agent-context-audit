import { Fragment, useState } from "react";
import type { Folder } from "../api";
import { folderName, number, tokens } from "../format";

const VIA_LABELS = { walk: "folder walk", rule: "rule", import: "import" } as const;

export function FolderTable({ folders }: { folders: Folder[] }) {
  const [open, setOpen] = useState<string | null>(folders.length === 1 ? folders[0].path : null);
  const max = Math.max(1, ...folders.map((f) => Math.max(f.claude.est_tokens, f.codex.est_tokens)));

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Folder</th>
            <th className="num">Claude Code</th>
            <th className="num">Codex</th>
            <th className="num">Files</th>
          </tr>
        </thead>
        <tbody>
          {folders.map((folder) => {
            const isOpen = open === folder.path;
            return (
              <Fragment key={folder.path}>
                <tr className="clickable" onClick={() => setOpen(isOpen ? null : folder.path)}>
                  <td>
                    <button type="button" className="disclosure" aria-expanded={isOpen}>
                      {isOpen ? "▾" : "▸"} <code>{folderName(folder.path)}</code>
                    </button>
                  </td>
                  <td className="num">
                    <Bar value={folder.claude.est_tokens} max={max} />
                    {folder.claude.conditional_est_tokens > 0 && (
                      <div className="muted small">
                        +{number(folder.claude.conditional_est_tokens)} conditional
                      </div>
                    )}
                  </td>
                  <td className="num">
                    <Bar value={folder.codex.est_tokens} max={max} warn={folder.codex.over_cap} />
                    {folder.codex.over_cap && <div className="small bad">over 32 KiB</div>}
                  </td>
                  <td className="num">{folder.claude.files.length}</td>
                </tr>
                {isOpen && (
                  <tr className="detail">
                    <td colSpan={4}>
                      <FolderDetail folder={folder} />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Bar({ value, max, warn }: { value: number; max: number; warn?: boolean }) {
  return (
    <div className="bar-cell">
      <span>{tokens(value)}</span>
      <div className="bar" aria-hidden="true">
        <div className={warn ? "bar-fill warn" : "bar-fill"} style={{ width: `${(value / max) * 100}%` }} />
      </div>
    </div>
  );
}

function FolderDetail({ folder }: { folder: Folder }) {
  const { claude, codex } = folder;
  return (
    <div className="folder-detail">
      <div>
        <h3>Claude Code loads, in order</h3>
        {claude.source === "agents_md" && (
          <p className="muted small">No CLAUDE.md on this path, so Claude Code reads AGENTS.md.</p>
        )}
        {claude.files.length === 0 ? (
          <p className="muted small">Nothing.</p>
        ) : (
          <ol className="file-chain">
            {claude.files.map((file) => (
              <li key={file.path}>
                <code>{file.path}</code>
                <span className="muted small">
                  {tokens(file.est_tokens)} tokens · {VIA_LABELS[file.via]}
                </span>
              </li>
            ))}
          </ol>
        )}
        {claude.conditional_rules.length > 0 && (
          <>
            <h3>Only when matching files are read</h3>
            <ul className="file-chain">
              {claude.conditional_rules.map((rule) => (
                <li key={rule.path}>
                  <code>{rule.path}</code>
                  <span className="muted small">
                    {tokens(rule.est_tokens)} tokens · {rule.globs.join(", ")}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      <div>
        <h3>Codex loads, in order</h3>
        {codex.files.length === 0 ? (
          <p className="muted small">Nothing. Codex reads AGENTS.md files only.</p>
        ) : (
          <ol className="file-chain">
            {codex.files.map((file) => (
              <li key={file.path}>
                <code>{file.path}</code>
                <span className="muted small">{tokens(file.est_tokens)} tokens</span>
              </li>
            ))}
          </ol>
        )}
        {codex.files.length > 0 && (
          <p className="muted small">{number(codex.total_bytes)} bytes of a 32,768 byte default limit.</p>
        )}
      </div>
    </div>
  );
}
