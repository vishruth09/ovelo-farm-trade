import type { ReactNode } from "react";
import { Briefcase, Crown, HardHat, ShieldCheck, ShoppingBag, Stethoscope, Store, type LucideIcon } from "lucide-react";
import { useT } from "../i18n";
import { useAuth } from "../lib/auth";
import { useFarm } from "../lib/farm";

export type RoleKey = "owner" | "supervisor" | "worker" | "vet" | "admin" | "seller" | "buyer";

const ROLE_ICON: Record<RoleKey, LucideIcon> = {
  owner: Crown,
  supervisor: ShieldCheck,
  worker: HardHat,
  vet: Stethoscope,
  admin: Briefcase,
  seller: Store,
  buyer: ShoppingBag,
};

/**
 * The role the signed-in person is acting in right now. On a farm that is their membership role for the selected farm
 * (an owner of one farm can be a worker on another); without a farm it falls back to their account roles.
 */
export function useRole(): { key: RoleKey; label: string; farmName: string | null } {
  const t = useT();
  const { user } = useAuth();
  const { farm } = useFarm();
  const roles = user?.roles || [];
  let key: RoleKey;
  if (farm) {
    key = ({ owner: "owner", manager: "supervisor", worker: "worker", veterinarian: "vet", admin: "admin" } as const)[farm.my_role] || "owner";
  } else if (roles.includes("admin")) key = "admin";
  else if (roles.includes("farm_owner")) key = "owner";
  else if (roles.includes("farm_manager")) key = "supervisor";
  else if (roles.includes("worker")) key = "worker";
  else if (roles.includes("veterinarian")) key = "vet";
  else if (roles.includes("seller")) key = "seller";
  else key = "buyer";
  return { key, label: t(`roleBadge.${key}`), farmName: farm?.name || null };
}

/** Coloured role pill shown next to the avatar, so it is always clear which view this is. */
export function RoleBadge({ compact = false }: { compact?: boolean }) {
  const t = useT();
  const { key, label, farmName } = useRole();
  const Icon = ROLE_ICON[key];
  const tip = farmName ? t("roleBadge.tipFarm", { role: label, farm: farmName }) : t("roleBadge.tip", { role: label });
  return (
    <span className={`role-badge role-${key}${compact ? " is-compact" : ""}`} title={tip}>
      <Icon size={14} strokeWidth={2} aria-hidden />
      <span className="role-badge-text">{label}</span>
      <span className="sr-only">{tip}</span>
    </span>
  );
}

/** Personalised greeting heading ("Good afternoon, Chinnu"). Role and farm go in <RoleMeta> below it. */
export function RoleGreeting({ name }: { name?: string | null }) {
  const t = useT();
  const { user } = useAuth();
  const h = new Date().getHours();
  const part = h < 12 ? "morning" : h < 17 ? "afternoon" : "evening";
  const first = (name ?? (user?.full_name || "")).trim().split(/\s+/)[0] || "";
  return <h1 className="greet">{first ? t(`dash.hello.${part}`, { name: first }) : t(`dash.helloAnon.${part}`)}</h1>;
}

/** Supporting line under the greeting: role badge, farm, and anything extra (e.g. the worker's assigned sheds). */
export function RoleMeta({ extra }: { extra?: ReactNode }) {
  const { farmName } = useRole();
  return (
    <p className="greet-meta">
      <RoleBadge compact />
      {farmName && <span className="greet-farm">{farmName}</span>}
      {extra && <span className="greet-extra">{extra}</span>}
    </p>
  );
}
