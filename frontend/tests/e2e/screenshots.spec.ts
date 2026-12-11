import { test, expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { launch } from "./helpers";

for (const theme of ["light", "dark"] as const) {
  test(`employee screens ${theme}`, async ({ browser }) => {
    const folder = resolve("../artifacts/miniapp");
    await mkdir(folder, { recursive: true });
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    await launch(page, 10003, theme);
    for (const [screen, route, heading] of [
      ["E02", "/wishes", "Мои пожелания"],
      ["E03", "/wishes/new", "Новое пожелание"],
      ["E04", "/wishes/1/edit", "Редактировать пожелание"],
      ["E05", "/profile", "Мой профиль"],
    ] as const) {
      await page.goto("/#" + route);
      await expect(
        page.getByRole("heading", { name: heading, exact: true }),
      ).toBeVisible();
      await page.screenshot({
        path: resolve(folder, `${screen}-${theme}-390.png`),
        fullPage: true,
        animations: "disabled",
      });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      ).toBe(true);
    }
    await context.close();
    const onboarding = await browser.newContext({
      viewport: { width: 390, height: 844 },
      reducedMotion: "reduce",
    });
    const first = await onboarding.newPage();
    await launch(first, 10005, theme);
    await expect(
      first.getByRole("heading", { name: "Давай познакомимся" }),
    ).toBeVisible();
    await first.screenshot({
      path: resolve(folder, `E01-${theme}-390.png`),
      fullPage: true,
      animations: "disabled",
    });
    await onboarding.close();
  });
}
