import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  BadgeCheck, Bell, Bookmark, Briefcase, Link2, Building2, CirclePlus, HardHat, House, Inbox, IndianRupee, LayoutDashboard, LineChart, ListChecks,
  Menu, Package, PanelLeftClose, PanelLeftOpen, Radio, Receipt, ShieldCheck, ShoppingBasket, ShoppingCart,
  Stethoscope, Store, User, UserPlus, Wrench, X, type LucideIcon,
} from "lucide-react";
import { useT } from "../i18n";
import { FarmSwitcher } from "./FarmSwitcher";
import { AiFab } from "./AiFab";
import { RoleBadge } from "./RoleBadge";
import { get } from "../lib/api";
import { isFarmUser, useAuth } from "../lib/auth";
import { farmCaps, useFarm } from "../lib/farm";
import { useSyncQueue } from "../lib/offline";
import { BrandLockup } from "./Brand";
import { AccountMenu } from "./AccountMenu";
import { useCart } from "../lib/cart";
import { SwitchBanner, ViewAsSwitcher } from "./AdminSwitch";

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
  // Acting as a veterinarian: on a farm where my role is vet, or with no farm of my own yet.
  const vetMode = hasRole("veterinarian") && (farm ? caps.vet : !hasRole("farm_owner") && !hasRole("worker") && !hasRole("farm_manager"));
  if (vetMode) {
    sections.push({ section: t("vw.nav.workspace"), items: [
      { to: "/", icon: LayoutDashboard, label: t("nav.dashboard"), primary: true },
      { to: "/vet/farms", icon: Building2, label: t("vw.myFarms"), primary: true },
      { to: "/vet/connections", icon: Link2, label: t("vw.connections"), primary: true },
    ] });
    if (farm) {
      sections.push({ section: t("vw.nav.clinical"), items: [{ to: "/health", icon: Stethoscope, label: t("vw.nav.health") }, { to: "/farm", icon: House, label: t("vw.nav.flocks") }] });
      sections.push({ section: t("vw.nav.surveillance"), items: [{ to: "/alerts", icon: Bell, label: t("vw.nav.alerts"), primary: true }] });
    }
    sections.push({ section: t("vw.nav.account"), items: [{ to: "/vet/profile", icon: BadgeCheck, label: t("vw.profileTitle") }] });
  } else if (isFarmUser(user)) {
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
      if (caps.owner) farmOps.push({ to: "/farm/vets", icon: Stethoscope, label: t("vw.ownerTitle") });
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
  const buyerWorkspace = hasRole("buyer") && !isFarmUser(user) && !hasRole("veterinarian");
  if (buyerWorkspace) {
    // Buyer workspace: only pages that work today are listed.
    sections.push({ section: t("bw.nav.workspace"), items: [
      { to: "/", icon: LayoutDashboard, label: t("nav.dashboard"), primary: true },
      { to: "/market", icon: ShoppingCart, label: t("nav.market"), primary: true },
      { to: "/market/suppliers", icon: Building2, label: t("shop.findSuppliers") },
    ] });
    sections.push({ section: t("bw.nav.purchasing"), items: [
      { to: "/cart", icon: ShoppingBasket, label: t("nav.cart"), primary: true },
      { to: "/saved", icon: Bookmark, label: t("bw.savedTitle") },
    ] });
    sections.push({ section: t("bw.nav.orders"), items: [{ to: "/orders", icon: Receipt, label: t("nav.myOrders"), primary: true }] });
    sections.push({ section: t("vw.nav.account"), items: [{ to: "/buyer/profile", icon: BadgeCheck, label: t("bw.profileTitle") }] });
  } else if (hasRole("buyer") || !isFarmUser(user)) {
    market.push({ to: "/market", icon: ShoppingCart, label: t("nav.market"), primary: !isFarmUser(user) });
    market.push({ to: "/market/suppliers", icon: Building2, label: t("shop.findSuppliers") });
    market.push({ to: "/cart", icon: ShoppingBasket, label: t("nav.cart"), primary: !isFarmUser(user) });
    if (hasRole("buyer", "seller")) market.push({ to: "/saved", icon: Bookmark, label: t("bw.savedTitle") });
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
    <NavLink to={item.to} end={item.to === "/" || item.to === "/market"} className="nav-link" title={collapsed ? item.label : undefined} aria-label={collapsed ? item.label : undefined}>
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

function UserMenu() {
  const { user } = useAuth();
  if (!user) return null;
  return (
    <div className="user-menu">
      <RoleBadge />
      <AccountMenu />
    </div>
  );
}

function TopBar({ onMenu }: { onMenu: () => void }) {
  const t = useT();
  const { user } = useAuth();
  const canAddFarm = !!user && (user.roles.includes("farm_owner") || user.roles.includes("admin"));
  const { data: cart } = useCart(!!user && (user.roles.includes("buyer") || user.roles.includes("seller")));
  const cartCount = cart?.count ?? 0;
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
      <FarmSwitcher canAddFarm={canAddFarm} />
      <div className="topbar-right">
        <SyncIndicator />
        {cartCount > 0 && (
          <NavLink to="/cart" className="icon-btn" aria-label={t("bw.cartCount", { n: cartCount })} title={t("bw.cartCount", { n: cartCount })}>
            <ShoppingBasket size={20} strokeWidth={1.75} aria-hidden />
            <span className="dot-count">{cartCount}</span>
          </NavLink>
        )}
        <NavLink to="/notifications" className="icon-btn" aria-label={t("nav.notificationsCount", { n: unread?.count ?? 0 })} title={t("nav.notificationsCount", { n: unread?.count ?? 0 })}>
          <Bell size={20} strokeWidth={1.75} aria-hidden />
          {unread && unread.count > 0 ? <span className="dot-count">{unread.count > 99 ? "99+" : unread.count}</span> : null}
        </NavLink>
        <ViewAsSwitcher />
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
    <>
    <SwitchBanner />
    <div className={`shell${collapsed ? " is-collapsed" : ""}`}>
      <a href="#main" className="skip-link">
        {t("nav.skip")}
      </a>
      <TopBar onMenu={() => setDrawer(true)} />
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
            <NavLink key={i.to} to={i.to} end={i.to === "/" || i.to === "/market"} className="bottom-link">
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
    </>
  );
}
