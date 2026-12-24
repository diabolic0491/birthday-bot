import { test, expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { launch } from "./helpers";
for (const theme of ["light", "dark"] as const) {
  test(`staff screens ${theme}`, async ({ page }) => {
    await mkdir(resolve("../artifacts/miniapp"), { recursive: true });
    await launch(page, 10001, theme);
    for (const [screen, route, heading] of [
      ["S01", "/staff", "Дни рождения"],
      ["S02", "/staff/birthdays", "Дни рождения"],
      ["S03", "/staff/employees", "Сотрудники"],
      ["S04", "/staff/employees/1", "Карточка сотрудника"],
      ["S05", "/staff/employees/new", "Новый сотрудник"],
      ["S06", "/staff/invitations/new", "Приглашение"],
    ] as const) {
      await page.goto("/#" + route);
      await expect(
        page.getByRole("heading", { name: heading, exact: true }),
      ).toBeVisible();
      if (screen === "S02") {
        await expect(page.getByRole("button", { name: "Все", exact: true })).toHaveAttribute("aria-pressed", "true");
        await expect(page.getByText("Анна Примерова", { exact: true })).toBeVisible();
        await expect(page.getByText("Ирина Образцова", { exact: true })).toBeVisible();
      }
      await page.screenshot({
        path: resolve(`../artifacts/miniapp/${screen}-${theme}-390.png`),
        fullPage: true,
        animations: "disabled",
      });
    }
  });
}
