import { useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  ChevronDown,
  ChevronRight,
  CircleHelp,
  ClipboardCheck,
  Code2,
  FileClock,
  LayoutDashboard,
  Menu,
  ShieldCheck,
  X,
} from "lucide-react";
import { api, type HealthStatus } from "./api";

const navigation = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/verify", label: "New verification", icon: ClipboardCheck },
  { to: "/reports", label: "Reports", icon: FileClock },
];

export function Layout({
  health,
  healthError,
  notice,
  onApiTokenChange,
  children,
}: {
  health: HealthStatus | null;
  healthError: string | null;
  notice?: string | null;
  onApiTokenChange: (token: string) => void;
  children: ReactNode;
}) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [apiToken, setApiToken] = useState("");
  const location = useLocation();

  return (
    <div className="app-shell">
      {mobileOpen && (
        <button
          className="mobile-backdrop"
          aria-label="Close navigation"
          onClick={() => setMobileOpen(false)}
        />
      )}
      <aside className={`sidebar ${mobileOpen ? "sidebar-open" : ""}`}>
        <div className="brand-row">
          <div className="brand-mark">
            <ShieldCheck size={21} strokeWidth={2.2} />
          </div>
          <div>
            <span className="brand-name">trustcode</span>
            <span className="brand-caption">VERIFICATION STUDIO</span>
          </div>
          <button
            className="icon-button mobile-close"
            aria-label="Close navigation"
            onClick={() => setMobileOpen(false)}
          >
            <X size={18} />
          </button>
        </div>

        <div className="workspace-picker">
          <div className="workspace-avatar">T</div>
          <div className="workspace-copy">
            <strong>Personal workspace</strong>
            <span>Local environment</span>
          </div>
          <ChevronDown size={15} className="workspace-chevron" />
        </div>

        <p className="nav-section-label">WORKSPACE</p>
        <nav className="primary-nav" aria-label="Main navigation">
          {navigation.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `nav-link ${isActive ? "nav-link-active" : ""}`
                }
                onClick={() => setMobileOpen(false)}
              >
                <Icon size={17} strokeWidth={1.8} />
                <span>{item.label}</span>
                {item.to === "/verify" && <span className="nav-plus">+</span>}
              </NavLink>
            );
          })}
        </nav>

        <div className="sidebar-bottom">
          <div className="api-card">
            <div className="api-card-title">
              <span className={`health-dot ${health ? "health-online" : ""}`} />
              API status
              <span className="api-state">
                {health ? "Connected" : healthError ? "Offline" : "Checking"}
              </span>
            </div>
            <p>
              {health
                ? `Pipeline ready · ${health.security_analyzer.available ? "Security scan available" : "Security scan unavailable"} · ${health.code_execution.enabled ? "OS-isolated test execution available" : "test execution disabled (no supported sandbox)"}`
                : healthError ?? "Checking backend availability"}
            </p>
            {health?.authentication_required && (
              <form
                className="api-token-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  onApiTokenChange(apiToken);
                }}
              >
                <label htmlFor="api-access-token">API bearer token</label>
                <input
                  id="api-access-token"
                  type="password"
                  autoComplete="off"
                  value={apiToken}
                  onChange={(event) => setApiToken(event.target.value)}
                  placeholder="Enter token for this session"
                />
                <button type="submit">Apply token</button>
                <small>Held in memory only; requests validate the token.</small>
              </form>
            )}
            {healthError && (
              <a href={`${api.baseUrl}/docs`} target="_blank" rel="noreferrer">
                Open API docs <ChevronRight size={13} />
              </a>
            )}
          </div>
          <div className="sidebar-footer">
            <div className="avatar">TC</div>
            <div className="profile-copy">
              <strong>TrustCode user</strong>
              <span>Local project</span>
            </div>
            <CircleHelp size={17} className="profile-help" />
          </div>
        </div>
      </aside>

      <div className="app-main">
        <header className="topbar">
          <button
            className="icon-button mobile-menu"
            aria-label="Open navigation"
            onClick={() => setMobileOpen(true)}
          >
            <Menu size={20} />
          </button>
          <div className="breadcrumbs">
            <span>TrustCode</span>
            <ChevronRight size={14} />
            <strong>{getPageName(location.pathname)}</strong>
          </div>
          <div className="topbar-right">
            <span className="environment-tag">
              <span className={`health-dot ${health ? "health-online" : ""}`} />
              {health ? "Backend connected" : "Backend offline"}
            </span>
            <div className="topbar-divider" />
            <div className="topbar-avatar">TC</div>
          </div>
        </header>
        <main className="page-content">
          {notice && (
            <div className="warning-banner" role="status">
              <ShieldCheck size={17} />
              <div>{notice}</div>
            </div>
          )}
          {children}
        </main>
        <footer className="app-footer">
          <span><Code2 size={14} /> TrustCode</span>
          <span>Requirement-centred · Evidence-based verification</span>
        </footer>
      </div>
    </div>
  );
}

function getPageName(pathname: string) {
  if (pathname === "/") return "Dashboard";
  if (pathname.startsWith("/verify")) return "New verification";
  if (pathname.startsWith("/progress")) return "Verification progress";
  if (pathname.includes("/requirements/")) return "Requirement details";
  if (pathname.startsWith("/requirements")) return "Requirement details";
  if (pathname.startsWith("/results")) return "Results";
  if (pathname.startsWith("/reports")) return "Reports";
  return "Workspace";
}
