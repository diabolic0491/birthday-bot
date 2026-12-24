import { test, expect } from "@playwright/test";
import { resolve } from "node:path";
import { launch } from "./helpers";
for (const theme of ["light", "dark"] as const) {
  test(`global and empty states ${theme}`, async ({ browser }) => {
    for (const [name, actor, age, title] of [
      ["denied", 10999, 0, "Нужно приглашение"],
      ["expired", 10003, 360, "Сессия завершена"],
      ["empty", 10006, 0, "Пока нет пожеланий"],
    ] as const) {
      const context = await browser.newContext({
        viewport: { width: 390, height: 844 },
      });
      const page = await context.newPage();
      await launch(page, actor, theme, age);
      await expect(page.getByRole("heading", { name: title })).toBeVisible();
      await page.screenshot({
        path: resolve(`../artifacts/miniapp/S15-${name}-${theme}-390.png`),
        fullPage: true,
        animations: "disabled",
      });
      await context.close();
    }
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      colorScheme: theme,
    });
    const outside = await context.newPage();
    await outside.route("https://telegram.org/js/telegram-web-app.js", (r) =>
      r.fulfill({ body: "", contentType: "application/javascript" }),
    );
    await outside.goto("/");
    await expect(
      outside.getByRole("heading", { name: "BirthdAI в Telegram" }),
    ).toBeVisible();
    await outside.screenshot({
      path: resolve(`../artifacts/miniapp/S15-outside-${theme}-390.png`),
      fullPage: true,
    });
    await context.close();
    const offline = await browser.newContext({
      viewport: { width: 390, height: 844 },
    });
    const page = await offline.newPage();
    await page.route("**/api/v1/auth/telegram", (r) => r.abort());
    await launch(page, 10003, theme);
    await expect(page.getByRole("alert")).toContainText("Нет соединения");
    await page.screenshot({
      path: resolve(`../artifacts/miniapp/S15-offline-${theme}-390.png`),
      fullPage: true,
    });
    await offline.close();
  });
}
