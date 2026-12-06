import { useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  ChevronRight,
  ClipboardCheck,
  Code2,
  FileClock,
  LayoutDashboard,
  Menu,
  Moon,
  ShieldCheck,
  Sun,
  X,
} from "lucide-react";
import type { HealthStatus } from "./api";

const navigation = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/verify", label: "New verification", icon: ClipboardCheck },
  { to: "/reports", label: "Reports", icon: FileClock },
];

export function Layout({
  health,
  theme,
  notice,
  onApiTokenChange,
  onThemeChange,
  children,
}: {
  health: HealthStatus | null;
  theme: "light" | "dark";
  notice?: string | null;
  onApiTokenChange: (token: string) => void;
  onThemeChange: () => void;
  children: ReactNode;
}) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [apiToken, setApiToken] = useState("");
  const location = useLocation();

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">Skip to content</a>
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
          {health?.authentication_required ? (
            <div className="api-card">
              <div className="api-card-title">Workspace access</div>
              <form
                className="api-token-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  onApiTokenChange(apiToken);
                }}
              >
                <label htmlFor="api-access-token">Session access token</label>
                <input
                  id="api-access-token"
                  type="password"
                  autoComplete="off"
                  value={apiToken}
                  onChange={(event) => setApiToken(event.target.value)}
                  placeholder="Enter token for this session"
                />
                <button type="submit">Apply token</button>
                <small>Used for this browser session.</small>
              </form>
            </div>
          ) : (
            <div className="sidebar-value-card">
              <strong>Evidence you can review</strong>
              <p>Compare each requirement with test results and code findings.</p>
            </div>
          )}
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
            <button
              className="theme-toggle"
              type="button"
              onClick={onThemeChange}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
              title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
            >
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
              <span>{theme === "dark" ? "Light mode" : "Dark mode"}</span>
            </button>
          </div>
        </header>
        <main className="page-content" id="main-content">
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
          <span>Test behavior. Review evidence. Assess requirements.</span>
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
