import { test, expect } from "@playwright/test";
import { launch } from "./helpers";

test("employee onboarding, wishes and profile use real API", async ({
  page,
}) => {
  await launch(page, 10002);
  await expect(
    page.getByRole("heading", { name: "Давай познакомимся" }),
  ).toBeVisible();
  await page.getByLabel("Имя", { exact: true }).fill("Мария");
  await page.getByLabel("Фамилия", { exact: true }).fill("Примерова");
  await page.getByLabel("День рождения", { exact: true }).fill("29.02");
  await page.getByRole("button", { name: "Проверить профиль" }).click();
  await page.getByRole("button", { name: "Сохранить профиль" }).click();
  await expect(
    page.getByRole("heading", { name: "Мои пожелания" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Добавить пожелание" }).click();
  await page
    .getByLabel("Что ты хочешь получить?")
    .fill("Книга без обязательной цены");
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Книга без обязательной цены" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Профиль", exact: true }).click();
  await expect(page.getByText("Мария Примерова")).toBeVisible();
  await expect(
    page.getByRole("navigation", { name: "Разделы" }).getByRole("link"),
  ).toHaveCount(3);
});

test("employee birthday list is read-only and includes staff and self", async ({ page }) => {
  await launch(page);
  await page.getByRole("navigation", { name: "Разделы" }).getByRole("link", { name: "Дни рождения" }).click();
  await expect(page.getByRole("heading", { name: "Дни рождения", exact: true })).toBeVisible();
  for (const name of ["Анна Примерова", "Алексей Модельный", "Ирина Образцова"]) {
    await expect(page.getByText(name, { exact: true })).toBeVisible();
    await expect(page.getByRole("link", { name })).toHaveCount(0);
  }
  await expect(page.getByText("15.06", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Сотрудники" })).toHaveCount(0);
});

test("private route cannot expose staff data to employee", async ({ page }) => {
  await launch(page);
  await expect(
    page.getByRole("heading", { name: "Мои пожелания" }),
  ).toBeVisible();
  await page.goto("/#/staff/employees");
  await expect(
    page.getByRole("heading", { name: "Мои пожелания" }),
  ).toBeVisible();
  expect(
    await page.evaluate(() =>
      Object.keys(localStorage).some((k) => /token|initData|profile/.test(k)),
    ),
  ).toBe(false);
});
