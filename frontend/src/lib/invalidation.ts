import type { QueryClient } from "@tanstack/react-query";

const keys = {
  employees: ["me", "profile", "employee", "employees", "employee-departments", "overview", "dashboard", "birthdays", "birthday-directory", "calendar", "invite-employees", "unlinked", "users", "wishes", "edit-wish", "employee-history", "audit", "audit-detail", "notification-log"],
  wishes: ["profile", "employee", "wishes", "edit-wish", "dashboard", "employee-history", "audit", "audit-detail"],
  calendar: ["calendar", "event", "date", "overview", "birthdays", "dashboard", "audit", "audit-detail", "notification-log"],
} as const;

export function invalidateDomain(cache: QueryClient, domain: keyof typeof keys) {
  return cache.invalidateQueries({ predicate: query => (keys[domain] as readonly unknown[]).includes(query.queryKey[0]) });
}
