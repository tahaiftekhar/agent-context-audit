import { Home } from "./pages/Home";
import { ReportPage } from "./pages/ReportPage";
import { navigate, usePath } from "./router";

export function App() {
  const path = usePath();
  const match = path.match(/^\/r\/([A-Za-z0-9_-]+)\/?$/);

  return (
    <div className="page">
      <header className="site-header">
        <a
          className="brand"
          href="/"
          onClick={(event) => {
            event.preventDefault();
            navigate("/");
          }}
        >
          Agent Context Audit
        </a>
        <span className="tagline">How much does your agent read before it starts?</span>
      </header>
      <main>{match ? <ReportPage key={match[1]} slug={match[1]} /> : <Home />}</main>
      <footer className="site-footer">
        Reads public repositories only and never writes to them. Token numbers are estimates.
      </footer>
    </div>
  );
}
