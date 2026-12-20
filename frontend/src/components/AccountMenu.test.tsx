// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { AccountMenu, initials } from "./AccountMenu";

const state = vi.hoisted(() => ({
  logout: vi.fn(async () => {}),
  user: { id: 1, full_name: "Shilpa Reddy", email: "shilpa.reddy.long.address@example.com", phone: null, roles: ["farm_owner"] } as Record<string, unknown> | null,
  farms: [{ id: 1, name: "Shilpa Poultry Farms", my_role: "owner" }] as { id: number; name: string; my_role: string }[],
  queue: [] as { status: string }[],
  unread: 0,
}));

vi.mock("../lib/auth", () => ({ useAuth: () => ({ user: state.user, logout: state.logout }) }));
vi.mock("../lib/farm", () => ({ useFarm: () => ({ farm: state.farms[0] ?? null, farms: state.farms }) }));
vi.mock("../lib/offline", () => ({ useSyncQueue: () => state.queue }));
vi.mock("../lib/api", () => ({ get: vi.fn(async () => ({ count: state.unread })) }));

function Where() {
  const loc = useLocation();
  return <output data-testid="where">{loc.pathname + loc.search}</output>;
}

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/"]}>
        <div>
          <button type="button">outside</button>
          <AccountMenu />
          <Routes>
            <Route path="*" element={<Where />} />
          </Routes>
        </div>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const trigger = screen.getByRole("button", { name: /Account menu for Shilpa Reddy/ });
  return { user, trigger };
}

beforeEach(() => {
  state.logout.mockClear();
  state.farms = [{ id: 1, name: "Shilpa Poultry Farms", my_role: "owner" }];
  state.queue = [];
  state.unread = 0;
});
afterEach(cleanup);

describe("initials", () => {
  it("uses first and last name", () => {
    expect(initials("Shilpa Reddy")).toBe("SR");
    expect(initials("vishruth")).toBe("V");
    expect(initials("  ")).toBe("?");
  });
});

describe("AccountMenu", () => {
  it("opens with the person's name, email, role pill and farm", async () => {
    const { user, trigger } = setup();
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    await user.click(trigger);
    const menu = screen.getByRole("menu");
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    expect(within(menu).getByText("Shilpa Reddy")).toBeTruthy();
    const email = within(menu).getByText("shilpa.reddy.long.address@example.com");
    expect(email.getAttribute("title")).toBe("shilpa.reddy.long.address@example.com");
    expect(within(menu).getByText("Farm Owner")).toBeTruthy();
    expect(within(menu).getByText("Shilpa Poultry Farms")).toBeTruthy();
    const items = within(menu).getAllByRole("menuitem").map((b) => b.textContent);
    expect(items).toEqual(["My profile", "Account settings", "Notifications", "Log out"]);
  });

  it("shows Switch farm only when the person has more than one farm", async () => {
    state.farms = [
      { id: 1, name: "Shilpa Poultry Farms", my_role: "owner" },
      { id: 2, name: "Bhongir Farm", my_role: "worker" },
    ];
    const { user, trigger } = setup();
    await user.click(trigger);
    expect(screen.getByRole("menuitem", { name: "Switch farm" })).toBeTruthy();
  });

  it("follows the farm role for the pill (a worker sees Worker)", async () => {
    state.farms = [{ id: 2, name: "Bhongir Farm", my_role: "worker" }];
    const { user, trigger } = setup();
    await user.click(trigger);
    expect(within(screen.getByRole("menu")).getByText("Worker")).toBeTruthy();
  });

  it("shows the unread notification count", async () => {
    state.unread = 3;
    const { user, trigger } = setup();
    await user.click(trigger);
    await waitFor(() => expect(screen.getByRole("menuitem", { name: /Notifications/ }).textContent).toContain("3"));
  });

  it("is keyboard accessible: arrows move, Esc closes and returns focus", async () => {
    const { user, trigger } = setup();
    trigger.focus();
    await user.keyboard("{ArrowDown}");
    const items = screen.getAllByRole("menuitem");
    await waitFor(() => expect(document.activeElement).toBe(items[0]));
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(items[1]);
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(items[items.length - 1]);
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(items[0]);
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(items[items.length - 1]);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("navigates and closes after picking an item", async () => {
    const { user, trigger } = setup();
    await user.click(trigger);
    await user.click(screen.getByRole("menuitem", { name: "Account settings" }));
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByTestId("where").textContent).toBe("/profile?tab=security");
  });

  it("closes on an outside click", async () => {
    const { user, trigger } = setup();
    await user.click(trigger);
    await user.click(screen.getByRole("button", { name: "outside" }));
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("logs out straight away when nothing is waiting to sync", async () => {
    const { user, trigger } = setup();
    await user.click(trigger);
    await user.click(screen.getByRole("menuitem", { name: "Log out" }));
    expect(state.logout).toHaveBeenCalledTimes(1);
  });

  it("asks first when records on this device have not reached the server", async () => {
    state.queue = [{ status: "pending" }, { status: "failed" }, { status: "synced" }];
    const { user, trigger } = setup();
    await user.click(trigger);
    await user.click(screen.getByRole("menuitem", { name: "Log out" }));
    expect(state.logout).not.toHaveBeenCalled();
    expect(screen.getByText(/2 record\(s\) on this device/)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Stay signed in" }));
    expect(state.logout).not.toHaveBeenCalled();
    await user.click(screen.getByRole("menuitem", { name: "Log out" }));
    await user.click(screen.getByRole("button", { name: "Log out anyway" }));
    expect(state.logout).toHaveBeenCalledTimes(1);
  });
});
