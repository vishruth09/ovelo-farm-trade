import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Bell, Briefcase, Building2, ChevronDown, CirclePlus, HardHat, House, Inbox, IndianRupee, LayoutDashboard, LineChart, ListChecks, LogOut, Mail,
  Menu, Package, PanelLeftClose, PanelLeftOpen, Radio, Receipt, ShieldCheck, ShoppingBasket, ShoppingCart,
  Stethoscope, Store, User, UserPlus, Wrench, X, type LucideIcon,
} from "lucide-react";
import { useT } from "../i18n";
import { FarmSwitcher } from "./FarmSwitcher";
import { AiFab } from "./AiFab";
import { RoleBadge, useRole } from "./RoleBadge";
import { get } from "../lib/api";
import { isFarmUser, useAuth } from "../lib/auth";
import { farmCaps, useFarm } from "../lib/farm";
import { useSyncQueue } from "../lib/offline";
import { BrandLockup } from "./Brand";
import { useCart } from "../lib/cart";

interface NavItem {
  to: string;
  icon: LucideIcon;
  label: string;
  primary?: boolean;
}

function useNav(): { section: string; items: NavItem[] }[] {
  const t = useT();
  const { user, hasRole } = useAuth();
  const { farm } = useFarm();
  const caps = farmCaps(farm);
  const sections: { section: string; items: NavItem[] }[] = [];
  if (isFarmUser(user)) {
    const daily: NavItem[] = [];
    if (caps.worker) daily.push({ to: "/", icon: House, label: t("nav.today"), primary: true });
    else if (caps.vet && !caps.manage) daily.push({ to: "/", icon: Stethoscope, label: t("nav.vetHome"), primary: true });
    else daily.push({ to: "/", icon: LayoutDashboard, label: t("nav.dashboard"), primary: true });
    const farmOps: NavItem[] = [];
    const business: NavItem[] = [];
    if (farm) {
      if (caps.ops) daily.push({ to: "/record", icon: CirclePlus, label: t("nav.record"), primary: true });
      daily.push({ to: "/tasks", icon: ListChecks, label: t("nav.tasks"), primary: true });
      // workers see their alerts on Today, so their 4th bottom tab is Find work
      if (caps.worker) daily.push({ to: "/jobs", icon: Briefcase, label: t("nav.findWork"), primary: true });
      daily.push({ to: "/alerts", icon: Bell, label: t("nav.alerts"), primary: !caps.worker });
      farmOps.push({ to: "/farm", icon: House, label: t("nav.farmSheds") });
      farmOps.push({ to: "/farms", icon: Building2, label: t("nav.myFarms") });
      if (caps.health || caps.ops) farmOps.push({ to: "/health", icon: Stethoscope, label: t("nav.health") });
      if (caps.ops) farmOps.push({ to: "/maintenance", icon: Wrench, label: t("nav.maintenance") });
      if (caps.manage) farmOps.push({ to: "/inventory", icon: Package, label: t("nav.inventory") });
      if (caps.manage) farmOps.push({ to: "/workers", icon: HardHat, label: t("nav.workers") });
      if (caps.manage) farmOps.push({ to: "/hiring", icon: UserPlus, label: t("nav.hiring") });
      if (caps.manage) farmOps.push({ to: "/sensors", icon: Radio, label: t("nav.sensors") });
      if (caps.finance) business.push({ to: "/finance", icon: IndianRupee, label: t("nav.finance") });
      if (!caps.worker) business.push({ to: "/analytics", icon: LineChart, label: t("nav.analytics") });
    } else if (hasRole("farm_owner")) {
      daily.push({ to: "/farms/new", icon: CirclePlus, label: t("nav.createFarm"), primary: true });
    }
    if (!farm && hasRole("worker")) {
      daily.push({ to: "/jobs", icon: Briefcase, label: t("nav.findWork"), primary: true });
      daily.push({ to: "/jobs/profile", icon: User, label: t("jobs.tabProfile"), primary: true });
    }
    sections.push({ section: t("nav.sectionDaily"), items: daily });
    if (farmOps.length) sections.push({ section: t("nav.sectionFarm"), items: farmOps });
    if (business.length) sections.push({ section: t("nav.sectionBusiness"), items: business });
  }
  const market: NavItem[] = [];
  if (hasRole("buyer") || !isFarmUser(user)) {
    market.push({ to: "/market", icon: ShoppingCart, label: t("nav.market"), primary: !isFarmUser(user) });
    market.push({ to: "/cart", icon: ShoppingBasket, label: t("nav.cart"), primary: !isFarmUser(user) });
    market.push({ to: "/orders", icon: Receipt, label: t("nav.myOrders"), primary: !isFarmUser(user) });
  }
  if (hasRole("seller")) {
    market.push({ to: "/seller", icon: Store, label: t("nav.sell"), primary: !isFarmUser(user) && !hasRole("buyer") });
    market.push({ to: "/orders?role=seller", icon: Inbox, label: t("nav.salesOrders") });
  }
  if (market.length) sections.push({ section: t("nav.sectionMarket"), items: market });
  if (hasRole("admin")) sections.push({ section: t("nav.sectionAdmin"), items: [{ to: "/admin", icon: ShieldCheck, label: t("nav.admin"), primary: !isFarmUser(user) }] });
  return sections;
}

function SidebarItem({ item, collapsed }: { item: NavItem; collapsed?: boolean }) {
  const Ico = item.icon;
  return (
    <NavLink to={item.to} end={item.to === "/"} className="nav-link" title={collapsed ? item.label : undefined} aria-label={collapsed ? item.label : undefined}>
      <Ico size={20} strokeWidth={1.75} className="nav-icon" aria-hidden />
      <span className="nav-label">{item.label}</span>
    </NavLink>
  );
}

function SyncIndicator() {
  const t = useT();
  const q = useSyncQueue();
  const pending = q.filter((o) => o.status === "pending").length;
  const failed = q.filter((o) => o.status === "failed").length;
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  if (online && !pending && !failed) return null;
  return (
    <NavLink to="/sync" className={`sync-pill ${failed ? "bad" : "warn"}`} title={t("sync.title")}>
      {!online && <span>{t("sync.offline")}</span>}
      {pending > 0 && <span>{t("sync.pendingCount", { n: pending })}</span>}
      {failed > 0 && <span>{t("sync.failedCount", { n: failed })}</span>}
    </NavLink>
  );
}

function initials(name?: string | null) {
  const parts = (name || "").trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] || "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}

function UserMenu() {
  const t = useT();
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const role = useRole();
  if (!user) return null;
  const first = (user.full_name || "").trim().split(/\s+/)[0] || "";
  return (
    <div className="user-menu" ref={ref}>
      <RoleBadge />
      <button className="avatar-btn" aria-haspopup="menu" aria-expanded={open} aria-label={t("nav.userMenuFor", { name: user.full_name, role: role.label })} title={t("nav.userMenu")} onClick={() => setOpen((o) => !o)}>
        <span className="avatar" aria-hidden>{initials(user.full_name)}</span>
        <span className="avatar-name" aria-hidden>{first}</span>
        <ChevronDown size={16} strokeWidth={1.75} className="avatar-caret" aria-hidden />
      </button>
      {open && (
        <div className="menu-pop" role="menu">
          <div className="menu-head">
            <strong>{user.full_name}</strong>
            <small className="muted">{user.email || user.phone}</small>
            <small className="muted">{role.farmName ? t("roleBadge.tipFarm", { role: role.label, farm: role.farmName }) : role.label}</small>
          </div>
          <button role="menuitem" className="menu-item" onClick={() => nav("/profile")}><User size={18} strokeWidth={1.75} aria-hidden /> {t("nav.profile")}</button>
          <button role="menuitem" className="menu-item" onClick={() => nav("/notifications")}><Mail size={18} strokeWidth={1.75} aria-hidden /> {t("nav.notifications")}</button>
          <hr />
          <button role="menuitem" className="menu-item" onClick={() => logout()}><LogOut size={18} strokeWidth={1.75} aria-hidden /> {t("auth.logout")}</button>
        </div>
      )}
    </div>
  );
}

/** Label of the nav item that matches the current page (longest matching path wins). */
function usePageTitle(nav: { section: string; items: NavItem[] }[]) {
  const loc = useLocation();
  const path = loc.pathname;
  let best: NavItem | null = null;
  for (const i of nav.flatMap((s) => s.items)) {
    const to = i.to.split("?")[0];
    const hit = to === "/" ? path === "/" : path === to || path.startsWith(`${to}/`);
    if (hit && (!best || to.length > best.to.split("?")[0].length)) best = i;
  }
  return best;
}

function TopBar({ onMenu, nav }: { onMenu: () => void; nav: { section: string; items: NavItem[] }[] }) {
  const t = useT();
  const page = usePageTitle(nav);
  const { user } = useAuth();
  const canAddFarm = !!user && (user.roles.includes("farm_owner") || user.roles.includes("admin"));
  const cart = useCart();
  const { data: unread } = useQuery({
    queryKey: ["unread"],
    queryFn: () => get<{ count: number }>("/notifications/unread-count"),
    refetchInterval: 60_000,
    enabled: !!user,
  });
  return (
    <header className="topbar">
      <button className="icon-btn menu-btn" onClick={onMenu} aria-label={t("nav.menu")} title={t("nav.menu")}>
        <Menu size={22} strokeWidth={1.75} aria-hidden />
      </button>
      <NavLink to="/" className="brand" aria-label={t("brand.home")}>
        <BrandLockup size={32} />
      </NavLink>
      {page && <h2 className="page-title" aria-hidden>{page.label}</h2>}
      <FarmSwitcher canAddFarm={canAddFarm} />
      <div className="topbar-right">
        <SyncIndicator />
        {cart.items.length > 0 && (
          <NavLink to="/cart" className="icon-btn" aria-label={t("nav.cart")} title={t("nav.cart")}>
            <ShoppingBasket size={20} strokeWidth={1.75} aria-hidden />
            <span className="dot-count">{cart.items.length}</span>
          </NavLink>
        )}
        <NavLink to="/notifications" className="icon-btn" aria-label={t("nav.notificationsCount", { n: unread?.count ?? 0 })} title={t("nav.notificationsCount", { n: unread?.count ?? 0 })}>
          <Bell size={20} strokeWidth={1.75} aria-hidden />
          {unread && unread.count > 0 ? <span className="dot-count">{unread.count > 99 ? "99+" : unread.count}</span> : null}
        </NavLink>
        <UserMenu />
      </div>
    </header>
  );
}

const COLLAPSE_KEY = "ovelo.sidebar.collapsed";

export function Layout() {
  const t = useT();
  const nav = useNav();
  const [drawer, setDrawer] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === "1");
  const loc = useLocation();
  useEffect(() => setDrawer(false), [loc.pathname, loc.search]);
  useEffect(() => {
    if (!drawer) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setDrawer(false);
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [drawer]);
  const toggleCollapsed = () =>
    setCollapsed((c) => {
      localStorage.setItem(COLLAPSE_KEY, c ? "0" : "1");
      return !c;
    });
  const primary = nav.flatMap((s) => s.items).filter((i) => i.primary).slice(0, 4);

  const links = (isCollapsed: boolean) => (
    <nav aria-label={t("nav.main")}>
      {nav.map((s) => (
        <div key={s.section} className="nav-section">
          <p className="nav-title">{s.section}</p>
          {s.items.map((i) => (
            <SidebarItem key={i.to} item={i} collapsed={isCollapsed} />
          ))}
        </div>
      ))}
    </nav>
  );

  return (
    <div className={`shell${collapsed ? " is-collapsed" : ""}`}>
      <a href="#main" className="skip-link">
        {t("nav.skip")}
      </a>
      <TopBar onMenu={() => setDrawer(true)} nav={nav} />
      <aside className="sidebar">
        <NavLink to="/" className="sidebar-brand" aria-label={t("brand.home")} title={collapsed ? t("app.name") : undefined}>
          <BrandLockup size={34} textClassName="nav-label" />
        </NavLink>
        <div className="sidebar-scroll">{links(collapsed)}</div>
        <button className="collapse-btn" onClick={toggleCollapsed} aria-pressed={collapsed} aria-label={collapsed ? t("nav.expand") : t("nav.collapse")} title={collapsed ? t("nav.expand") : t("nav.collapse")}>
          {collapsed ? <PanelLeftOpen size={20} strokeWidth={1.75} aria-hidden /> : <PanelLeftClose size={20} strokeWidth={1.75} aria-hidden />}
          <span className="nav-label">{t("nav.collapse")}</span>
        </button>
      </aside>
      <div className={`drawer-backdrop${drawer ? " open" : ""}`} onClick={() => setDrawer(false)} aria-hidden={!drawer}>
        <aside className="drawer" onClick={(e) => e.stopPropagation()} aria-label={t("nav.menu")} inert={!drawer}>
          <div className="drawer-head">
            <span className="brand">
              <BrandLockup size={30} />
            </span>
            <button className="icon-btn" onClick={() => setDrawer(false)} aria-label={t("common.close")}>
              <X size={20} strokeWidth={1.75} aria-hidden />
            </button>
          </div>
          {links(false)}
        </aside>
      </div>
      <main id="main" className="main" tabIndex={-1}>
        <Outlet />
      </main>
      <AiFab />
      <nav className="bottom-nav" aria-label={t("nav.quick")}>
        {primary.map((i) => {
          const Ico = i.icon;
          return (
            <NavLink key={i.to} to={i.to} end={i.to === "/"} className="bottom-link">
              <Ico size={22} strokeWidth={1.75} aria-hidden />
              <span>{i.label}</span>
            </NavLink>
          );
        })}
        <button className="bottom-link" onClick={() => setDrawer(true)}>
          <Menu size={22} strokeWidth={1.75} aria-hidden />
          <span>{t("nav.more")}</span>
        </button>
      </nav>
    </div>
  );
}
