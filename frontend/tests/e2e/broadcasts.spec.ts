import { test, expect } from "@playwright/test";
import { launch } from "./helpers";

test("admin can select all or individual and confirm exactly the preview", async ({ page }) => {
  await launch(page, 10001);
  await page.getByRole("link", { name: "Настройки", exact: true }).click();
  await page.getByRole("link", { name: "Рассылка", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Рассылка" })).toBeVisible();
  await page.getByRole("button", { name: "Тестовое сообщение", exact: true }).click();
  await expect(page.getByLabel("Текст сообщения")).toHaveValue(/тестовое/);
  const checkboxes = page.getByRole("checkbox");
  await expect(checkboxes.first()).toBeVisible();
  const total = await checkboxes.count();
  expect(total).toBeGreaterThan(1);
  await page.getByRole("button", { name: "Все", exact: true }).click();
  await expect(page.getByText(`Выбрано: ${total} из ${total}`)).toBeVisible();
  await page.getByRole("button", { name: "Снять все", exact: true }).click();
  await expect(page.getByRole("button", { name: "Предпросмотр", exact: true })).toBeDisabled();
  await checkboxes.first().check();
  await expect(page.getByText(`Выбрано: 1 из ${total}`)).toBeVisible();
  await page.getByRole("button", { name: "Предпросмотр", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Получателей: 1" })).toBeVisible();
  await page.getByRole("button", { name: "Отменить предпросмотр" }).click();
  await page.getByLabel("Текст сообщения").fill("Синтетическое объявление");
  await page.getByRole("button", { name: "Все", exact: true }).click();
  await page.getByRole("button", { name: "Предпросмотр", exact: true }).click();
  await expect(page.getByText("Синтетическое объявление", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: `Получателей: ${total}` })).toBeVisible();
  await page.getByRole("button", { name: "Отправить сообщение", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Подтвердить рассылку?" })).toBeVisible();
  await page.getByRole("button", { name: "Подтвердить", exact: true }).click();
  // Synthetic E2E API has no polling bot; it can only queue, never send a Telegram message.
  await expect(page.getByText(`В очереди · получателей: ${total}`)).toBeVisible();
});

test("manager does not receive broadcast controls", async ({ page }) => {
  await launch(page, 10004);
  await page.getByRole("link", { name: "Настройки", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Настройки" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Рассылка", exact: true })).toHaveCount(0);
  await page.goto("/#/staff/broadcasts");
  await expect(page.getByRole("heading", { name: "Настройки" })).toBeVisible();
});
