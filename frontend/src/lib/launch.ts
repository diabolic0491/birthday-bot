// Telegram's script reads launch parameters before the application module starts.
// Remove SDK credentials from the fragment; keep only allowlisted navigation.
export function cleanLaunchHash(hash: string) {
  if (!hash.includes("tgWebApp")) return hash;
  const route = hash.slice(1).split(/[?&]/)[0];
  const allowed =
    /^\/(?:staff(?:\/(?:employees\/\d+|events\/\d+|calendar))?|wishes|profile|birthdays)?$/;
  return "#" + (allowed.test(route) ? route : "/");
}
