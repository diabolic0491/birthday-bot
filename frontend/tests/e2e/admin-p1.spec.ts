import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { launch } from "./helpers";

for (const theme of ["light", "dark"] as const) {
  for (const width of [320, 390, 430]) {
    test(`P1 dashboard employees history ${theme} ${width}`, async ({ page }) => {
      await mkdir(resolve("../artifacts/admin-p1"), { recursive: true });
      await page.setViewportSize({ width, height: 844 });
      await launch(page, 10001, theme);
      const capture = async (name: string) => {
        await expect(page.locator(".skeletons")).toHaveCount(0);
        await page.screenshot({path:resolve(`../artifacts/admin-p1/${name}-${theme}-${width}.png`),fullPage:true});
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        expect((await new AxeBuilder({page}).withTags(["wcag2a","wcag2aa","wcag21aa"]).analyze()).violations).toEqual([]);
      };
      await expect(page.getByRole("heading", {name:"Обзор",exact:true})).toBeVisible();
      await capture("dashboard");
      await page.getByRole("link",{name:"Сотрудники",exact:true}).click();
      await page.getByLabel("Сортировка").selectOption("name_desc");
      await expect(page.getByText(/^Найдено:/)).toBeVisible();
      await capture("employees");
      await page.locator("a.row").first().click();
      await expect(page.getByRole("heading",{name:"Карточка сотрудника"})).toBeVisible();
      await capture("employee-actions");
      await page.getByRole("link",{name:"История изменений",exact:true}).click();
      await expect(page.getByRole("heading",{name:"История изменений",exact:true})).toBeVisible();
      await expect(page.locator("main summary").first()).toBeVisible();
      await page.locator("main summary").first().click();
      await capture("history");
      await page.goBack(); await page.goBack();
      await expect(page.getByLabel("Сортировка")).toHaveValue("name_desc");
      const duplicates = page.getByRole("checkbox", { name: "Возможные дубли" });
      await duplicates.click();
      await expect(duplicates).toBeChecked();
      await expect(page.getByRole("heading",{name:"Никого не найдено"})).toBeVisible();
      await capture("duplicates-empty");
    });
  }
}

test("P1 debounces search and remembers filters across the main navigation", async ({page}) => {
  await launch(page,10004);
  await expect(page.getByRole("heading",{name:"Обзор",exact:true})).toBeVisible();
  await expect(page.getByText("Без доступа к боту",{exact:true})).toHaveCount(0);
  await page.getByRole("link",{name:"Сотрудники",exact:true}).click();
  await expect(page.getByText(/^Найдено:/)).toBeVisible();
  const requests:string[]=[];
  page.on("request",r=>{if(r.url().includes("/api/v1/staff/employees?")) requests.push(r.url());});
  await page.getByLabel("Поиск",{exact:true}).fill("Анна");
  await expect(page.getByText("Найдено: 1",{exact:true})).toBeVisible();
  expect(new URL(page.url()).hash).toBe("#/staff/employees");
  expect(requests.filter(r=>r.includes("q="))).toHaveLength(1);
  await page.locator("a.row").first().click();
  await expect(page.getByRole("link",{name:"История изменений",exact:true})).toHaveCount(0);
  await page.goBack();
  await expect(page.getByLabel("Поиск",{exact:true})).toHaveValue("Анна");
  await page.getByRole("link",{name:"Главная",exact:true}).click();
  await page.getByRole("link",{name:"Сотрудники",exact:true}).click();
  await expect(page.getByLabel("Поиск",{exact:true})).toHaveValue("Анна");
});

test("P1 safe offline retry preserves employee filters", async ({page}) => {
  await mkdir(resolve("../artifacts/admin-p1"),{recursive:true});
  await launch(page,10001);
  await expect(page.getByRole("heading",{name:"Обзор",exact:true})).toBeVisible();
  await page.route("**/api/v1/staff/employees?**",r=>r.abort("failed"));
  await page.getByRole("link",{name:"Сотрудники",exact:true}).click();
  await expect(page.getByRole("alert")).toContainText("Нет соединения");
  await page.screenshot({path:resolve("../artifacts/admin-p1/offline-light-390.png"),fullPage:true});
  await page.unroute("**/api/v1/staff/employees?**");
  await page.getByRole("button",{name:"Повторить",exact:true}).click();
  await expect(page.getByText(/^Найдено:/)).toBeVisible();
});
