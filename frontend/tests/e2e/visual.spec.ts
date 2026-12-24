import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { resolve } from "node:path";
import { launch } from "./helpers";
for (const theme of ["light", "dark"] as const) {
  for (const width of [320, 390, 430, 1280]) {
    test(`employee visual ${theme} ${width}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 844 });
      await page.emulateMedia({ reducedMotion: "reduce" });
      await launch(page, 10003, theme);
      await expect(
        page.getByRole("heading", { name: "Мои пожелания", exact: true }),
      ).toBeVisible();
      await expect(page.locator(".skeletons")).toHaveCount(0);
      await expect(page).toHaveScreenshot(`wishes-${theme}-${width}.png`, {
        fullPage: true,
        animations: "disabled",
      });
      const audit = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze();
      expect(audit.violations).toEqual([]);
      await page.getByRole("link", { name: "Профиль", exact: true }).click();
      await expect(
        page.getByRole("heading", { name: "Мой профиль" }),
      ).toBeVisible();
      await expect(page.locator(".skeletons")).toHaveCount(0);
      await expect(page).toHaveScreenshot(`profile-${theme}-${width}.png`, {
        fullPage: true,
        animations: "disabled",
        mask: [page.locator("main small")],
      });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      ).toBe(true);
    });
  }
  test(`staff accessibility and narrow calendar ${theme}`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 844 });
    await launch(page, 10001, theme);
    for (const [route, title] of [
      ["calendar", "Календарь"],
      ["settings", "Настройки"],
      ["events/new", "Новое событие"],
      ["excel", "Импорт и экспорт"],
      ["access", "Доступ"],
    ]) {
      await page.goto("/#/staff/" + route);
      await expect(
        page.getByRole("heading", { name: title, exact: true }),
      ).toBeVisible();
      await expect(page.locator(".skeletons")).toHaveCount(0);
      const audit = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze();
      expect(audit.violations).toEqual([]);
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      ).toBe(true);
    }
    for (const width of [360, 768]) {
      await page.setViewportSize({ width, height: 844 });
      await page.goto("/#/staff/calendar");
      await expect(
        page.getByRole("heading", { name: "Календарь" }),
      ).toBeVisible();
      await page.screenshot({
        path: resolve(`../artifacts/miniapp/S07-${theme}-${width}.png`),
        fullPage: true,
      });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      ).toBe(true);
    }
  });
}
test("dirty form asks before navigation and offline preserves the draft", async ({
  page,
}) => {
  await launch(page);
  await expect(
    page.getByRole("heading", { name: "Мои пожелания", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Добавить пожелание" }).click();
  await page
    .getByLabel("Что ты хочешь получить?")
    .fill("Незавершённое пожелание");
  await page.getByRole("button", { name: "Назад", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: "Отменить изменения?" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Отмена", exact: true }).click();
  await expect(page.getByLabel("Что ты хочешь получить?")).toHaveValue(
    "Незавершённое пожелание",
  );
  await page.route("**/api/v1/me/wishes", (route) => route.abort());
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Нет соединения");
  await expect(page.getByLabel("Что ты хочешь получить?")).toHaveValue(
    "Незавершённое пожелание",
  );
});
