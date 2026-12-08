import {
  AlertTriangle,
  BarChart3,
  BookOpen,
  Briefcase,
  ChevronsLeft,
  ChevronsRight,
  FileOutput,
  FileText,
  KeyRound,
  ClipboardList,
  Home,
  List,
  Megaphone,
  ScrollText,
  Sheet,
  Shield,
  SlidersHorizontal,
  Users,
  Webhook,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useLayoutEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { ErrorBoundary } from "./ui/ErrorBoundary";
import { useAuth } from "./auth";
import { loadJSON, saveJSON } from "./lib/store";
import { useNeeds } from "./lib/problems";
import { CrumbProvider } from "./ui/crumb";
import { Logo } from "./ui/Logo";
import { TopBar } from "./ui/TopBar";

type Item = { to: string; label: string; icon: LucideIcon; perm?: string | string[]; role?: string };
const GROUPS: { title: string; items: Item[] }[] = [
  {
    title: "Work",
    items: [
      { to: "/jobs", label: "My leads", icon: Briefcase, role: "expert" },
      { to: "/today", label: "Today", icon: Home, perm: "bookings.view", role: "ops-admin" },
      { to: "/bookings", label: "Bookings", icon: ClipboardList, perm: "bookings.view", role: "ops-admin" },
      { to: "/problems", label: "Needs you", icon: AlertTriangle, perm: "bookings.view", role: "ops-admin" },
      { to: "/dashboards", label: "Dashboard", icon: BarChart3, perm: "dashboards.view" },
      { to: "/reports", label: "Reports", icon: Sheet, perm: ["exports.manage", "exports.download"] },
      // forms filled on their own; the page lists only those this person may use
      { to: "/entry-forms", label: "Forms", icon: FileText, role: "ops-admin" },
    ],
  },
  {
    title: "Templates",
    items: [
      { to: "/forms", label: "Form builder", icon: FileText, perm: "forms.view" },
      { to: "/library", label: "Library", icon: BookOpen, perm: "library.view" },
      { to: "/lists", label: "Master lists", icon: List, perm: "forms.view" },
      { to: "/pdf", label: "PDF templates", icon: FileOutput, perm: "pdf_templates.view" },
    ],
  },
  {
    title: "Settings",
    items: [
      { to: "/users", label: "Users", icon: Users, perm: "users.view" },
      { to: "/notices", label: "Notices", icon: Megaphone, perm: "notices.manage" },
      { to: "/roles", label: "Roles & permissions", icon: Shield, perm: "roles.manage" },
      { to: "/integrations", label: "Integrations", icon: Webhook, perm: "integrations.manage" },
      { to: "/api-keys", label: "API keys", icon: KeyRound, perm: "api_keys.manage" },
      { to: "/settings", label: "Settings", icon: SlidersHorizontal, perm: "settings.view", role: "ops-admin" },
      { to: "/audit", label: "Audit log", icon: ScrollText, perm: "audit.view" },
    ],
  },
];

/** Ops only ever work with bookings: these pages and nothing else (no templates, lists,
 *  users), whatever permissions their role has behind the scenes. */
export const OPS_PAGES = ["/today", "/bookings", "/problems", "/dashboards", "/reports", "/settings", "/entry-forms"];

/** Which links a person sees: by permission, and by role (the expert has a different home). */
export function visibleNav(role: string, can: (p: string) => boolean): { title: string; items: Item[] }[] {
  return GROUPS.map((g) => ({
    title: g.title,
    items: g.items.filter((i) => {
      if (i.role === "expert") return role === "expert";
      if (i.role === "ops-admin" && role === "expert") return false;
      if (role === "ops" && !OPS_PAGES.includes(i.to)) return false;
      return !i.perm || [i.perm].flat().some(can);
    }),
  })).filter((g) => g.items.length > 0);
}

export function Layout() {
  const { me, can } = useAuth();
  const { total } = useNeeds();
  const [collapsed, setCollapsed] = useState(() => loadJSON<boolean>("vayu:nav:collapsed", false));
  // the staff app's name in the tab; a page's own title (PageHeader, usePageTitle) comes after it
  const { pathname } = useLocation();
  useLayoutEffect(() => {
    document.title = "Vayu";
  }, [pathname]);
  useEffect(() => saveJSON("vayu:nav:collapsed", collapsed), [collapsed]);
  if (!me) return null;
  return (
    <CrumbProvider>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <div className={`shell${collapsed ? " collapsed" : ""}`}>
        <nav className="side" aria-label="Main">
          <div className="side-top">
            <Link to={me?.role === "expert" ? "/jobs" : "/today"} className="logo-link" title="Go to the start page">
              <Logo markOnly={collapsed} />
            </Link>
            <button
              className="icon-btn dark side-toggle"
              aria-label={collapsed ? "Expand the menu" : "Collapse the menu"}
              aria-pressed={collapsed}
              title={collapsed ? "Expand" : "Collapse"}
              onClick={() => setCollapsed(!collapsed)}
            >
              {collapsed ? <ChevronsRight size={18} /> : <ChevronsLeft size={18} />}
            </button>
          </div>
          {visibleNav(me.role, can).map((g) => (
            <div key={g.title}>
              <div className="group">{collapsed ? "·" : g.title}</div>
              {g.items.map((i) => (
                <NavLink key={i.to} to={i.to} title={i.label}>
                  <i.icon size={18} aria-hidden />
                  <span className="nav-label">{i.label}</span>
                  {i.to === "/problems" && total > 0 && <span className="nav-badge">{total}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="body">
          <TopBar />
          <main className="main" id="main" tabIndex={-1}>
            {/* a page that crashes keeps the menu; going to another page clears it */}
            <ErrorBoundary key={pathname}>
              <Outlet />
            </ErrorBoundary>
          </main>
        </div>
      </div>
    </CrumbProvider>
  );
}
