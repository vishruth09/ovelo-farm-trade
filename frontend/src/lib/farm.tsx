import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { get } from "./api";
import { isFarmUser, useAuth } from "./auth";
import type { Batch, Farm, Meta, Shed } from "./types";

interface FarmCtx {
  farms: Farm[];
  farm: Farm | null;
  farmId: number | null;
  setFarmId: (id: number) => void;
  loading: boolean;
}

const Ctx = createContext<FarmCtx>({ farms: [], farm: null, farmId: null, setFarmId: () => {}, loading: false });

export function FarmProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const enabled = isFarmUser(user) || !!user?.roles.includes("admin");
  const { data: farms = [], isLoading } = useQuery({ queryKey: ["farms"], queryFn: () => get<Farm[]>("/farms"), enabled });
  const [farmId, setFarmIdState] = useState<number | null>(() => Number(localStorage.getItem("ovelo.farm")) || null);

  useEffect(() => {
    if (farms.length && !farms.some((f) => f.id === farmId)) setFarmIdState(farms[0].id);
  }, [farms, farmId]);

  const value = useMemo(() => {
    const farm = farms.find((f) => f.id === farmId) || null;
    return {
      farms,
      farm,
      farmId: farm?.id ?? null,
      loading: enabled && isLoading,
      setFarmId: (id: number) => {
        localStorage.setItem("ovelo.farm", String(id));
        setFarmIdState(id);
      },
    };
  }, [farms, farmId, isLoading, enabled]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useFarm = () => useContext(Ctx);

export function useSheds(farmId: number | null) {
  return useQuery({
    queryKey: ["sheds", farmId],
    queryFn: () => get<Shed[]>(`/farms/${farmId}/sheds`),
    enabled: !!farmId,
  });
}

export function useBatches(farmId: number | null, status?: string) {
  return useQuery({
    queryKey: ["batches", farmId, status ?? "all"],
    queryFn: () => get<Batch[]>(`/farms/${farmId}/batches${status ? `?status=${status}` : ""}`),
    enabled: !!farmId,
  });
}

export function useMeta() {
  return useQuery({ queryKey: ["meta"], queryFn: () => get<Meta>("/meta"), staleTime: Infinity });
}

/** Farm-level capabilities, mirroring the server's checks for showing/hiding UI. The server still enforces them. */
export function farmCaps(farm: Farm | null) {
  const r = farm?.my_role;
  return {
    manage: r === "owner" || r === "manager" || r === "admin",
    owner: r === "owner" || r === "admin",
    ops: r === "owner" || r === "manager" || r === "worker" || r === "admin",
    health: r === "owner" || r === "manager" || r === "veterinarian" || r === "admin",
    finance: !!farm?.can_view_finance,
    worker: r === "worker",
    vet: r === "veterinarian",
  };
}
