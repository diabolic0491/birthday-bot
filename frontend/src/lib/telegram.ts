export interface TelegramBridge {
  initData: string;
  colorScheme?: "light" | "dark";
  viewportStableHeight?: number;
  safeAreaInset?: { top: number; bottom: number };
  contentSafeAreaInset?: { top: number; bottom: number };
  ready: () => void;
  expand?: () => void;
  onEvent?: (event: string, handler: () => void) => void;
  offEvent?: (event: string, handler: () => void) => void;
  BackButton?: {
    show: () => void;
    hide: () => void;
    onClick: (fn: () => void) => void;
    offClick: (fn: () => void) => void;
  };
  enableClosingConfirmation?: () => void;
  disableClosingConfirmation?: () => void;
  openLink?: (url: string) => void;
  openTelegramLink?: (url: string) => void;
  HapticFeedback?: { notificationOccurred: (type: "success") => void };
}
declare global {
  interface Window {
    Telegram?: { WebApp: TelegramBridge };
  }
}
export const telegram = () => window.Telegram?.WebApp;
export type Theme = "auto" | "light" | "dark";
export function readTheme(): Theme {
  try {
    const saved = localStorage.getItem("birthdai-theme");
    return saved === "light" || saved === "dark" ? saved : "auto";
  } catch {
    return "auto";
  }
}
export function applyTheme(theme: Theme) {
  const tg = telegram();
  document.documentElement.dataset.theme =
    theme === "auto"
      ? tg?.colorScheme ||
        (window.matchMedia("(prefers-color-scheme: dark)").matches
          ? "dark"
          : "light")
      : theme;
  try {
    localStorage.setItem("birthdai-theme", theme);
  } catch {
    /* Preference only, never credentials. */
  }
}
export function syncViewport() {
  const tg = telegram();
  const root = document.documentElement;
  root.style.setProperty(
    "--safe-top",
    `max(env(safe-area-inset-top,0px), ${Math.max(tg?.safeAreaInset?.top || 0, tg?.contentSafeAreaInset?.top || 0)}px)`,
  );
  root.style.setProperty(
    "--safe-bottom",
    `max(env(safe-area-inset-bottom,0px), ${Math.max(tg?.safeAreaInset?.bottom || 0, tg?.contentSafeAreaInset?.bottom || 0)}px)`,
  );
  if (tg?.viewportStableHeight)
    root.style.setProperty("--viewport-height", `${tg.viewportStableHeight}px`);
}
export function openLink(url: string) {
  const parsed = new URL(url);
  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    parsed.username ||
    parsed.password
  )
    return;
  const tg = telegram();
  if (tg?.openLink) tg.openLink(url);
  else window.open(url, "_blank", "noopener,noreferrer");
}
export function successHaptic() {
  telegram()?.HapticFeedback?.notificationOccurred("success");
}
