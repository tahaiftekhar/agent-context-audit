import type { ReactNode } from "react";

export const number = (value: number): string => value.toLocaleString("en-US");

/** "~1,240" — every token number in the UI goes through this, so it always reads as an estimate. */
export const tokens = (value: number): string => `~${number(value)}`;

export const folderName = (path: string): string => (path === "" ? "(repository root)" : path + "/");

/** Finding messages mark code with `backticks`. Render those as <code>, the rest as text. */
export function inlineCode(text: string): ReactNode[] {
  return text.split("`").map((part, index) => (index % 2 === 1 ? <code key={index}>{part}</code> : part));
}

export const KIND_LABELS: Record<string, string> = {
  claude_md: "CLAUDE.md",
  claude_local_md: "CLAUDE.local.md",
  agents_md: "AGENTS.md",
  agents_override_md: "AGENTS.override.md",
  rule: "rule",
  import: "imported",
};
