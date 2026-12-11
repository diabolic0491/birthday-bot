import { type Page } from "@playwright/test";
import { createHmac, randomUUID } from "node:crypto";

export async function launch(
  page: Page,
  actor = 10003,
  theme: "light" | "dark" = "light",
  ageSeconds = 0,
) {
  const values: Record<string, string> = {
    auth_date: String(Math.floor(Date.now() / 1000) - ageSeconds),
    user: JSON.stringify({ id: actor, first_name: "Синтетика" }),
    query_id: randomUUID(),
  };
  const secret = createHmac("sha256", "WebAppData")
    .update("123456:synthetic_test_token")
    .digest();
  values.hash = createHmac("sha256", secret)
    .update(
      Object.keys(values)
        .sort()
        .map((k) => `${k}=${values[k]}`)
        .join("\n"),
    )
    .digest("hex");
  const initData = new URLSearchParams(values).toString();
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ body: "", contentType: "application/javascript" }),
  );
  await page.addInitScript(
    ({ initData, theme }) => {
      window.Telegram = {
        WebApp: {
          initData,
          colorScheme: theme,
          ready() {},
          expand() {},
          BackButton: { show() {}, hide() {}, onClick() {}, offClick() {} },
          enableClosingConfirmation() {},
          disableClosingConfirmation() {},
          HapticFeedback: { notificationOccurred() {} },
          openLink() {},
        },
      };
    },
    { initData, theme },
  );
  await page.goto("/");
}
