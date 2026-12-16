import type { Finding, Severity } from "../api";
import { inlineCode } from "../format";

const ORDER: Severity[] = ["high", "warning", "info"];
const LABELS: Record<Severity, string> = { high: "High", warning: "Warning", info: "Note" };

export function Findings({ findings }: { findings: Finding[] }) {
  if (findings.length === 0) {
    return <div className="card">Nothing to report. The instruction files look tidy.</div>;
  }
  const sorted = [...findings].sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity));
  return (
    <ul className="findings">
      {sorted.map((finding, index) => (
        <li key={index} className={`finding ${finding.severity}`}>
          <span className="badge">{LABELS[finding.severity]}</span>
          <div>
            <p>{inlineCode(finding.message)}</p>
            <span className="muted small">{finding.code}</span>
          </div>
        </li>
      ))}
    </ul>
  );
}
