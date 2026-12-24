import { test, expect } from "@playwright/test";
import { resolve } from "node:path";
import { mkdir } from "node:fs/promises";
import { launch } from "./helpers";
for (const theme of ["light", "dark"] as const) {
  for (const width of [320, 390, 430]) {
    test(`admin v2 ${theme} ${width}`, async ({ page }) => {
      await mkdir(resolve("../artifacts/admin-v2"), { recursive: true });
      await page.setViewportSize({ width, height: 844 });
      await launch(page, 10001, theme);
      await expect(
        page.getByRole("heading", { name: "Дни рождения", exact: true }),
      ).toBeVisible();
      await page.goto("/#/staff/excel");
      await expect(
        page.getByRole("heading", { name: "Импорт и экспорт" }),
      ).toBeVisible();
      await page.screenshot({
        path: resolve(
          `../artifacts/admin-v2/import-export-${theme}-${width}.png`,
        ),
        fullPage: true,
      });
      await page
        .getByLabel("Файл сотрудников")
        .setInputFiles(resolve("../artifacts/e2e-import.xlsx"));
      await page.getByRole("button", { name: "Проверить файл" }).click();
      await expect(
        page.getByRole("heading", { name: "Предпросмотр импорта" }),
      ).toBeVisible();
      await expect(page.getByRole("status", { name: "Загрузка" })).toHaveCount(
        0,
      );
      await page.getByText("Строка 2 · Готово", { exact: false }).click();
      await page.screenshot({
        path: resolve(`../artifacts/admin-v2/preview-${theme}-${width}.png`),
        fullPage: true,
      });
      await page
        .getByRole("button", { name: "Отменить импорт", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Подтвердить", exact: true })
        .click();
      await expect(
        page.getByRole("heading", { name: "Предпросмотр импорта" }),
      ).toHaveCount(0);
      await page.goto("/#/staff/journal");
      await expect(
        page.getByRole("heading", { name: "Журнал и аудит" }),
      ).toBeVisible();
      await expect(page.getByRole("status", { name: "Загрузка" })).toHaveCount(
        0,
      );
      await expect(
        page.getByRole("status").filter({ hasText: "Импорт отменён" }),
      ).toHaveCount(0);
      await page.screenshot({
        path: resolve(`../artifacts/admin-v2/audit-${theme}-${width}.png`),
        fullPage: true,
      });
      await page
        .getByRole("button", { name: "Детали", exact: true })
        .first()
        .click();
      const detail = page.getByRole("heading", { name: /^Запись \d+/ });
      await expect(detail).toBeVisible();
      await expect(
        page.getByRole("status").filter({ hasText: "Импорт отменён" }),
      ).toHaveCount(0);
      await detail
        .locator("..")
        .screenshot({
          path: resolve(
            `../artifacts/admin-v2/audit-detail-${theme}-${width}.png`,
          ),
        });
      await page
        .getByRole("button", { name: "Уведомления", exact: true })
        .click();
      await expect(page.getByRole("status", { name: "Загрузка" })).toHaveCount(
        0,
      );
      await expect(
        page.locator("summary").filter({ hasText: "День рождения" }).first(),
      ).toBeVisible();
      await page
        .locator("summary")
        .filter({ hasText: "День рождения" })
        .first()
        .click();
      await page.screenshot({
        path: resolve(`../artifacts/admin-v2/deliveries-${theme}-${width}.png`),
        fullPage: true,
      });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      ).toBe(true);
    });
  }
}

test("compatible export round-trip updates by ID and keeps the actor session", async ({
  page,
}) => {
  await launch(page, 10001);
  await expect(
    page.getByRole("heading", { name: "Дни рождения", exact: true }),
  ).toBeVisible();
  await page.goto("/#/staff/excel");
  const pending = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать файл", exact: true }).click();
  const file = await pending;
  const path = resolve("../artifacts/admin-v2/roundtrip.xlsx");
  await file.saveAs(path);
  await page.getByLabel("Режим импорта").selectOption("update");
  await page.getByLabel("Файл сотрудников").setInputFiles(path);
  await page.getByRole("button", { name: "Проверить файл" }).click();
  await expect(
    page.getByRole("heading", { name: "Предпросмотр импорта" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Подтвердить импорт", exact: true })
    .click();
  await page.getByRole("button", { name: "Подтвердить", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Предпросмотр импорта" }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("status").filter({ hasText: "Обработано:" }),
  ).toBeVisible();
  await page.goto("/#/staff/journal");
  await expect(
    page.getByRole("heading", { name: "Журнал и аудит" }),
  ).toBeVisible();
  await expect(page.getByText("Подтверждено · Импорт")).toBeVisible();
});
