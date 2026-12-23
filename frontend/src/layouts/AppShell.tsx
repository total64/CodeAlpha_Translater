import React, { useEffect, useState } from "react";
import { NavLink, Link } from "react-router-dom";
import {
  FileText,
  Globe,
  HelpCircle,
  Image as ImageIcon,
  Languages,
  Mic,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  Sun,
} from "lucide-react";
import { useTheme } from "../contexts/ThemeContext";
import { useWorkspace } from "../contexts/WorkspaceContext";

const PRIMARY_NAV = [
  { to: "/translate", icon: Languages, label: "Text" },
  { to: "/documents", icon: FileText, label: "Document" },
  { to: "/images", icon: ImageIcon, label: "Image" },
  { to: "/audio", icon: Mic, label: "Audio" },
];

const SIDEBAR_STORAGE_KEY = "abayaai_sidebar_expanded";

export function AppShell({ children }: { children: React.ReactNode }) {
  const { theme, toggleTheme } = useTheme();
  const { health } = useWorkspace();

  const [expanded, setExpanded] = useState<boolean>(() => {
    const saved = localStorage.getItem(SIDEBAR_STORAGE_KEY);
    return saved === null ? true : saved === "true";
  });

  useEffect(() => {
    localStorage.setItem(SIDEBAR_STORAGE_KEY, String(expanded));
  }, [expanded]);

  const languageBadgeText =
    health?.catalogue_languages && health.catalogue_languages >= 190
      ? "190+ Languages"
      : `${health?.catalogue_languages ?? "190+"} Languages`;

  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      {/* Top Navbar */}
      <header className="h-14 shrink-0 sticky top-0 z-50 lux-rail border-b px-4 sm:px-6 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <Link
            to="/translate"
            aria-label="AbayaAI Home"
            className="inline-flex items-center gap-2.5 hover:opacity-85 transition-opacity"
          >
            <Globe className="w-6 h-6 lux-accent shrink-0" strokeWidth={1.6} />
            <span className="font-sans font-semibold text-lg tracking-tight lux-accent whitespace-nowrap">
              AbayaAI
            </span>
          </Link>
        </div>

        <div className="flex items-center gap-4 sm:gap-6 text-sm">
          <Link
            to="/settings"
            className="inline-flex items-center gap-1.5 lux-accent font-medium hover:opacity-85 transition-opacity whitespace-nowrap"
            title="Inspect global language capability matrix"
          >
            <Languages className="w-4 h-4 shrink-0" strokeWidth={1.6} />
            <span className="hidden sm:inline">{languageBadgeText}</span>
          </Link>

          <Link
            to="/about"
            className="inline-flex items-center gap-1.5 lux-accent font-medium hover:opacity-85 transition-opacity whitespace-nowrap"
            title="About & Help"
          >
            <HelpCircle className="w-4 h-4 shrink-0" strokeWidth={1.6} />
            <span className="hidden sm:inline">Help</span>
          </Link>

          <button
            id="theme-toggle-btn"
            type="button"
            onClick={toggleTheme}
            title={theme === "dark" ? "Switch to Light theme" : "Switch to Dark theme"}
            aria-label="Toggle color theme"
            className="w-8 h-8 rounded-[2px] flex items-center justify-center lux-accent hover:bg-[var(--accent-soft)] transition-colors"
          >
            {theme === "dark" ? (
              <Sun className="w-5 h-5" strokeWidth={1.6} />
            ) : (
              <Moon className="w-5 h-5" strokeWidth={1.6} />
            )}
          </button>
        </div>
      </header>

      {/* Body: Collapsible Side Navbar + Main Content */}
      <div className="flex-1 flex min-w-0">
        <aside
          data-expanded={expanded}
          className={`shrink-0 sticky top-14 h-[calc(100vh-3.5rem)] z-40 lux-rail border-r flex flex-col justify-between py-4 transition-[width] duration-200 ease-in-out ${
            expanded ? "w-52 px-3" : "w-16 sm:w-[72px] px-2.5"
          }`}
          aria-label="Primary navigation"
        >
          <div className="flex flex-col gap-5">
            {/* Expand / Collapse Toggle */}
            <button
              id="sidebar-toggle-btn"
              type="button"
              onClick={() => setExpanded((v) => !v)}
              title={expanded ? "Collapse navigation" : "Expand navigation"}
              aria-label={expanded ? "Collapse sidebar" : "Expand sidebar"}
              aria-expanded={expanded}
              className={`h-10 rounded-[2px] flex items-center lux-muted hover:text-[var(--accent)] lux-hover transition-colors ${
                expanded ? "px-3 justify-between" : "justify-center"
              }`}
            >
              {expanded && (
                <span className="text-[10px] uppercase tracking-[0.18em] lux-subtle whitespace-nowrap">
                  Modes
                </span>
              )}
              {expanded ? (
                <PanelLeftClose className="w-4 h-4 shrink-0" strokeWidth={1.6} />
              ) : (
                <PanelLeftOpen className="w-4 h-4 shrink-0" strokeWidth={1.6} />
              )}
            </button>

            {/* Primary 4 Mode Links */}
            <nav className="flex flex-col gap-1.5">
              {PRIMARY_NAV.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    title={item.label}
                    aria-label={item.label}
                    className={({ isActive }) =>
                      `h-11 rounded-[2px] flex items-center transition-colors ${
                        expanded ? "px-3 gap-3 justify-start" : "justify-center"
                      } ${
                        isActive
                          ? "lux-nav-active"
                          : "lux-muted hover:text-[var(--text-primary)] lux-hover"
                      }`
                    }
                  >
                    <Icon className="w-5 h-5 shrink-0" strokeWidth={1.5} />
                    {expanded && (
                      <span className="text-sm font-medium whitespace-nowrap truncate">
                        {item.label}
                      </span>
                    )}
                  </NavLink>
                );
              })}
            </nav>
          </div>

          {/* Bottom Utility Links (About & Settings — Theme moved to Top Navbar) */}
          <div className="flex flex-col gap-1.5 border-t lux-border pt-3">
            <NavLink
              to="/about"
              title="About"
              aria-label="About"
              className={({ isActive }) =>
                `h-10 rounded-[2px] flex items-center transition-colors ${
                  expanded ? "px-3 gap-3 justify-start" : "justify-center"
                } ${
                  isActive
                    ? "lux-nav-active"
                    : "lux-muted hover:text-[var(--text-primary)] lux-hover"
                }`
              }
            >
              <HelpCircle className="w-5 h-5 shrink-0" strokeWidth={1.5} />
              {expanded && (
                <span className="text-sm font-medium whitespace-nowrap truncate">
                  About
                </span>
              )}
            </NavLink>

            <NavLink
              to="/settings"
              title="Settings"
              aria-label="Settings"
              className={({ isActive }) =>
                `h-10 rounded-[2px] flex items-center transition-colors ${
                  expanded ? "px-3 gap-3 justify-start" : "justify-center"
                } ${
                  isActive
                    ? "lux-nav-active"
                    : "lux-muted hover:text-[var(--text-primary)] lux-hover"
                }`
              }
            >
              <Settings className="w-5 h-5 shrink-0" strokeWidth={1.5} />
              {expanded && (
                <span className="text-sm font-medium whitespace-nowrap truncate">
                  Settings
                </span>
              )}
            </NavLink>
          </div>
        </aside>

        {/* Main Workspace */}
        <main className="flex-1 min-w-0 max-w-[1440px] w-full mx-auto px-5 sm:px-10 lg:px-14 pt-3 sm:pt-4 pb-8 flex flex-col">
          {children}
        </main>
      </div>
    </div>
  );
}
