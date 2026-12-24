import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Button, EmptyState, ThemeRow } from "../src/components/ui";
import { applyTheme } from "../src/lib/telegram";
import { profilePayload } from "../src/features/profile/Profile";
import { QueryClient } from "@tanstack/react-query";
import { invalidateDomain } from "../src/lib/invalidation";
import { syncViewport } from "../src/lib/telegram";

it("invalidates affected domains while preserving filter memory and unrelated screens", async () => {
  const cache = new QueryClient();
  cache.setQueryData(["dashboard"], { active: 1 });
  cache.setQueryData(["wishes", "own", 0], []);
  cache.setQueryData(["schedule"], { hour: 9 });
  cache.setQueryData(["view-state", "employees"], "department=Пример");
  await invalidateDomain(cache, "wishes");
  expect(cache.getQueryState(["dashboard"])?.isInvalidated).toBe(true);
  expect(cache.getQueryState(["wishes", "own", 0])?.isInvalidated).toBe(true);
  expect(cache.getQueryState(["schedule"])?.isInvalidated).toBe(false);
  expect(cache.getQueryData(["view-state", "employees"])).toBe("department=Пример");
  cache.clear();
  expect(cache.getQueryData(["view-state", "employees"])).toBeUndefined();
});

it("uses Telegram safe areas and stable viewport without persisting user data", () => {
  window.Telegram = { WebApp: { initData: "", ready: vi.fn(), viewportStableHeight: 700,
    safeAreaInset: { top: 24, bottom: 20 }, contentSafeAreaInset: { top: 40, bottom: 16 } } };
  syncViewport();
  expect(document.documentElement.style.getPropertyValue("--safe-top")).toContain("40px");
  expect(document.documentElement.style.getPropertyValue("--safe-bottom")).toContain("20px");
  expect(document.documentElement.style.getPropertyValue("--viewport-height")).toBe("700px");
});

describe("BirthdAI components", () => {
  it("blocks duplicate submission during request", () => {
    const save = vi.fn();
    render(
      <Button busy onClick={save}>
        Сохранить
      </Button>,
    );
    expect(screen.getByRole("button")).toBeDisabled();
  });
  it("has a real empty state without a fake wish", () => {
    render(<EmptyState />);
    expect(screen.getByText("Пока нет пожеланий")).toBeInTheDocument();
    expect(screen.queryByText("150 BYN")).not.toBeInTheDocument();
  });
  it("applies explicit and Telegram dark theme", () => {
    window.Telegram = {
      WebApp: { initData: "", ready: vi.fn(), colorScheme: "dark" },
    };
    applyTheme("auto");
    expect(document.documentElement.dataset.theme).toBe("dark");
    applyTheme("light");
    expect(document.documentElement.dataset.theme).toBe("light");
  });
  it("keeps absent birthday year null including February 29", () => {
    expect(
      profilePayload({
        first_name: "Анна",
        last_name: "Примерова",
        birthday: "29.02",
      }),
    ).toEqual({
      first_name: "Анна",
      last_name: "Примерова",
      birth_day: 29,
      birth_month: 2,
      birth_year: null,
    });
  });
  it("offers only a theme preference in browser storage", () => {
    render(
      <MemoryRouter>
        <ThemeRow />
      </MemoryRouter>,
    );
    expect(screen.getByRole("combobox")).toBeInTheDocument();
    expect(localStorage.getItem("access_token")).toBeNull();
  });
});

describe("session and safe link boundary", () => {
  it("expires the in-memory token and emits 401", async () => {
    const { setToken } = await import("../src/lib/api");
    vi.useFakeTimers();
    const callback = vi.fn();
    window.addEventListener("api-denied", callback);
    setToken("synthetic", new Date(Date.now() + 1000).toISOString());
    vi.advanceTimersByTime(1001);
    expect(callback).toHaveBeenCalledOnce();
    expect((callback.mock.calls[0][0] as CustomEvent).detail).toBe(401);
    setToken();
    window.removeEventListener("api-denied", callback);
    vi.useRealTimers();
  });
  it("never opens a credential-bearing URL", async () => {
    const { openLink } = await import("../src/lib/telegram");
    const open = vi.fn();
    window.Telegram = {
      WebApp: { initData: "", ready: vi.fn(), openLink: open },
    };
    openLink("https://user:pass@example.invalid");
    openLink("javascript:alert(1)");
    expect(open).not.toHaveBeenCalled();
    openLink("https://example.invalid");
    expect(open).toHaveBeenCalledOnce();
  });
});

it("keeps only safe deep navigation while discarding Telegram launch parameters", async () => {
  const { cleanLaunchHash } = await import("../src/lib/launch");
  expect(
    cleanLaunchHash(
      "#/staff/employees/12?tgWebAppData=synthetic&tgWebAppVersion=9.0",
    ),
  ).toBe("#/staff/employees/12");
  expect(cleanLaunchHash("#tgWebAppData=synthetic&tgWebAppVersion=9.0")).toBe(
    "#/",
  );
  expect(cleanLaunchHash("#/staff/employees?q=test")).toBe(
    "#/staff/employees?q=test",
  );
  expect(cleanLaunchHash("#/evil?tgWebAppData=synthetic")).toBe("#/");
});

it("uses the private response filename and keeps credentials out of the download URL", async () => {
  const { download, setToken } = await import("../src/lib/api");
  vi.useFakeTimers();
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    value: vi.fn(() => "blob:synthetic"),
  });
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    value: vi.fn(),
  });
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(function (this: HTMLAnchorElement) {
      expect(this.download).toBe("birthdai-wishes-2026-12-17.xlsx");
    });
  const fetcher = vi
    .spyOn(globalThis, "fetch")
    .mockResolvedValue(
      new Response("synthetic", {
        headers: {
          "Content-Disposition":
            'attachment; filename="birthdai-wishes-2026-12-17.xlsx"',
        },
      }),
    );
  setToken("synthetic-memory-only");
  await download("/admin/excel/export/wishes");
  expect(fetcher.mock.calls[0][0]).toBe("/api/v1/admin/excel/export/wishes");
  expect(click).toHaveBeenCalledOnce();
  vi.runAllTimers();
  setToken();
  vi.useRealTimers();
});
