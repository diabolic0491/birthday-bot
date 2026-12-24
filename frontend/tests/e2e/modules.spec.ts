import { test, expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { launch } from "./helpers";
for (const theme of ["light", "dark"] as const) {
  test(`remaining staff screens ${theme}`, async ({ page }) => {
    await mkdir(resolve("../artifacts/miniapp"), { recursive: true });
    await launch(page, 10001, theme);
    for (const [screen, route, heading] of [
      ["S07", "/staff/calendar", "Календарь"],
      ["S08", "/staff/events/1", "Событие"],
      ["S09", "/staff/events/new", "Новое событие"],
      ["S10", "/staff/settings", "Настройки"],
      ["S11", "/staff/access", "Доступ"],
      ["S12", "/staff/notifications", "Мои уведомления"],
      ["S12-schedule", "/staff/schedule", "Расписание"],
      ["S12-recipients", "/staff/recipients", "Получатели"],
      ["S12-workdays", "/staff/workdays", "Рабочие дни"],
      ["S12-journal", "/staff/journal", "Журнал и аудит"],
      ["S13", "/staff/excel", "Импорт и экспорт"],
      ["S14", "/profile", "Мой профиль"],
    ] as const) {
      await page.goto("/#" + route);
      await expect(
        page.getByRole("heading", { name: heading, exact: true }),
      ).toBeVisible();
      await expect(page.getByRole("status", { name: "Загрузка" })).toHaveCount(
        0,
      );
      await page.screenshot({
        path: resolve(`../artifacts/miniapp/${screen}-${theme}-390.png`),
        fullPage: true,
        animations: "disabled",
      });
    }
    await page.goto("/#/staff/events/1");
    await page
      .getByRole("button", { name: "Отменить событие", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.screenshot({
      path: resolve(`../artifacts/miniapp/S15-confirm-${theme}-390.png`),
      fullPage: true,
      animations: "disabled",
    });
  });
}
test("staff creates employee and event through preview, changes personal preferences", async ({
  page,
}) => {
  await launch(page, 10001);
  await expect(
    page.getByRole("heading", { name: "Дни рождения", exact: true }),
  ).toBeVisible();
  await page.goto("/#/staff/employees/new");
  await page.getByLabel("Имя", { exact: true }).fill("Тестовая");
  await page.getByLabel("Фамилия", { exact: true }).fill("Синтетика");
  await page.getByLabel("День рождения", { exact: true }).fill("15.06");
  await page.getByRole("button", { name: "Проверить карточку" }).click();
  await page.getByRole("button", { name: "Сохранить сотрудника" }).click();
  await expect(
    page.getByRole("heading", { name: "Карточка сотрудника" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Тестовая Синтетика" }),
  ).toBeVisible();
  await page.goto("/#/staff/events/new");
  await page.getByLabel("Название", { exact: true }).fill("Модельная встреча");
  await page.getByRole("button", { name: "Проверить событие" }).click();
  await page.getByRole("button", { name: "Сохранить событие" }).click();
  await expect(
    page.getByRole("heading", { name: "Событие", exact: true }),
  ).toBeVisible();
  await expect(page).toHaveURL(/#\/staff\/events\/\d+$/);
  await page.goto("/#/staff/notifications");
  await page.getByLabel("Дополнительно в рабочий день").uncheck();
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Сохранено" }),
  ).toBeVisible();
});
test("manager gets four tabs and no admin settings", async ({ page }) => {
  await launch(page, 10004);
  await expect(
    page.getByRole("navigation", { name: "Разделы" }).getByRole("link"),
  ).toHaveCount(4);
  await page.getByRole("link", { name: "Настройки", exact: true }).click();
  await expect(page.getByRole("link", { name: "Импорт и экспорт" })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Доступ", exact: true }),
  ).toHaveCount(0);
});

test("Excel template download and real import preview confirmation", async ({
  page,
}) => {
  await launch(page, 10001);
  await expect(
    page.getByRole("heading", { name: "Дни рождения", exact: true }),
  ).toBeVisible();
  await page.goto("/#/staff/excel");
  const file = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать шаблон" }).click();
  await expect(await file).toBeTruthy();
  await page
    .getByLabel("Файл сотрудников")
    .setInputFiles(resolve("../artifacts/e2e-import.xlsx"));
  await page.getByRole("button", { name: "Проверить файл" }).click();
  await expect(
    page.getByRole("heading", { name: "Предпросмотр импорта" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Подтвердить импорт" }).click();
  await page.getByRole("button", { name: "Подтвердить", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Обработано: 1" }),
  ).toBeVisible();
});
