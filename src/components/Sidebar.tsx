import React, { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  Home,
  Video,
  Calendar,
  BookOpen,
  LineChart,
  MessageCircle,
  MessagesSquare,
  Settings,
  PanelLeftClose,
  PanelLeftOpen,
  Menu,
  UserRound,
  LogOut,
  Presentation,
} from "lucide-react";

interface NavItemDef {
  key: string;
  path: string;
  label: string;
  icon: React.ComponentType<{ size?: number; className?: string }>;
}

const NAV_ITEMS: NavItemDef[] = [
  { key: "dashboard", path: "/dashboard", label: "Home", icon: Home },
  { key: "interview", path: "/personal-interview", label: "Interview", icon: Video },
  { key: "role-play", path: "/free-role-play", label: "Free Role Play", icon: MessagesSquare },
  { key: "presentation", path: "/presentation", label: "Presentation", icon: Presentation },
  { key: "plan", path: "/plan", label: "Learning Plan", icon: Calendar },
  { key: "exercise", path: "/exercises", label: "Exercises", icon: BookOpen },
  { key: "progress", path: "/progress", label: "Progress", icon: LineChart },
  { key: "coaching", path: "/coaching", label: "Coaching", icon: MessageCircle },
  { key: "settings", path: "/settings", label: "Settings", icon: Settings },
];

export const Sidebar: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();

  const [isCollapsed, setIsCollapsed] = useState(() => {
    return (
      (window.innerWidth > 600 && window.innerWidth <= 850) ||
      localStorage.getItem("commio_sidebar_collapsed") === "true"
    );
  });
  const [mobileOpenPath, setMobileOpenPath] = useState<string | null>(null);
  const isMobileOpen =
    mobileOpenPath === location.pathname &&
    document.body.classList.contains("sidebar-open");

  const [profileName, setProfileName] = useState("Reem Mousa");

  useEffect(() => {
    document.body.classList.remove("sidebar-open");
  }, [location.pathname]);

  useEffect(() => {
    try {
      const savedProfile = JSON.parse(sessionStorage.getItem("commioProfile") || "{}");
      if (typeof savedProfile.fullName === "string" && savedProfile.fullName.trim()) {
        setProfileName(savedProfile.fullName.trim());
      }
    } catch {
      // keep fallback
    }
  }, []);

  useEffect(() => {
    if (isCollapsed && window.innerWidth > 600) {
      document.body.classList.add("sidebar-collapsed");
    } else {
      document.body.classList.remove("sidebar-collapsed");
    }
    localStorage.setItem("commio_sidebar_collapsed", String(isCollapsed));
  }, [isCollapsed]);

  const toggleSidebar = () => {
    const isMobile = window.innerWidth <= 600;
    if (isMobile) {
      const nextOpen = !document.body.classList.contains("sidebar-open");
      document.body.classList.toggle("sidebar-open", nextOpen);
      setMobileOpenPath(nextOpen ? location.pathname : null);
    } else {
      setIsCollapsed((prev) => !prev);
    }
  };

  const handleSignOut = (e: React.MouseEvent) => {
    e.preventDefault();
    sessionStorage.removeItem("commioUser");
    sessionStorage.removeItem("commioProfile");
    navigate("/signin");
  };

  const getActiveKey = () => {
    const p = location.pathname.toLowerCase();
    if (p === "/" || p.includes("dashboard")) return "dashboard";
    if (p.includes("free-role-play")) return "role-play";
    if (p.includes("interview") || p.includes("live-session")) return "interview";
    if (p.includes("presentation")) return "presentation";
    if (p.includes("plan")) return "plan";
    if (p.includes("exercise")) return "exercise";
    if (p.includes("progress")) return "progress";
    if (p.includes("coaching")) return "coaching";
    if (p.includes("setting")) return "settings";
    return "dashboard";
  };

  const activeKey = getActiveKey();
  const isProfilePage = location.pathname.includes("profile");

  return (
    <>
      <button
        className="mobile-sidebar-trigger"
        type="button"
        aria-label={isMobileOpen ? "Close navigation" : "Open navigation"}
        aria-expanded={isMobileOpen}
        onClick={toggleSidebar}
      >
        <Menu size={20} />
      </button>
      <aside className="sidebar" id="sidebar">
        <div className="sidebar-inner">
          <div>
            <div className="logo-header">
              <Link
                to="/dashboard"
                className="logo-link"
                id="sidebarLogoLink"
                title="Commio - Click to expand sidebar"
                onClick={(e) => {
                  if (isCollapsed) {
                    e.preventDefault();
                    toggleSidebar();
                  }
                }}
              >
                <div className="brand-logo-frame">
                  <img
                    className="brand-logo"
                    src="/logo.png"
                    alt="Commio"
                    width="285"
                    height="65"
                  />
                </div>
                <div className="brand-logo-collapsed" aria-hidden="true">
                  <div className="logo-mark-icon" title="Expand Sidebar">
                    <div className="logo-mark-crop"></div>
                  </div>
                </div>
              </Link>

              <button
                className="sidebar-toggle-btn"
                id="sidebarToggleBtn"
                type="button"
                aria-label="Toggle sidebar"
                aria-expanded={!isCollapsed}
                title={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
                onClick={toggleSidebar}
              >
                {isCollapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
              </button>
            </div>

            <nav className="navigation" aria-label="Main navigation">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                const isActive = item.key === activeKey;
                return (
                  <Link
                    key={item.key}
                    to={item.path}
                    className={`nav-item${isActive ? " active" : ""}`}
                    aria-current={isActive ? "page" : undefined}
                    data-label={item.label}
                    title={item.label}
                  >
                    <Icon size={18} />
                    <span>{item.label}</span>
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="profile-area">
            <div className="profile-actions">
              <Link
                to="/profile"
                className={`profile profile-link${isProfilePage ? " active" : ""}`}
                aria-current={isProfilePage ? "page" : undefined}
                title={`${profileName} - Profile`}
              >
                <div className="avatar" aria-hidden="true">
                  <UserRound size={18} />
                </div>
                <span className="profile-info">
                  <span className="profile-name">{profileName}</span>
                  <span className="profile-type">Personal</span>
                </span>
              </Link>

              <a
                className="profile-logout"
                href="#logout"
                onClick={handleSignOut}
                aria-label="Sign out"
                title="Sign out"
              >
                <LogOut size={18} />
              </a>
            </div>
          </div>
        </div>
      </aside>
    </>
  );
};
