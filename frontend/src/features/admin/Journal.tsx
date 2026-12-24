import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { components } from "../../lib/schema";
import {
  Button,
  Card,
  ErrorState,
  Field,
  PageHeader,
  Skeleton,
} from "../../components/ui";
import { Pager } from "../staff/Staff";
type S = components["schemas"];
const names: Record<string, string> = {
  bootstrapped: "Создан первый администратор",
  all_private: "Все назначенные получатели",
  responsible_id: "Ответственный ID",
  linked_user_id: "Привязанный аккаунт ID",
  approved_by_id: "Назначивший ID",
  authorized: "Назначение разрешено",
  is_working: "Рабочий день",
  day: "Дата",
  employee: "Сотрудник",
  user: "Аккаунт",
  invitation: "Приглашение",
  wishlist: "Пожелание",
  event: "Событие",
  recipient: "Получатель",
  reminders: "Расписание",
  calendar: "Календарь",
  import: "Импорт",
  export: "Экспорт",
  security: "Безопасность",
  file_delivery: "Файл",
  manual_broadcast: "Ручная рассылка",
  previewed: "Предпросмотр",
  finished: "Завершено",
  expired: "Истёк срок",
  created: "Создано",
  updated: "Изменено",
  archived: "Архивировано",
  restored: "Восстановлено",
  deleted: "Удалено",
  access_changed: "Изменён доступ",
  own_profile_saved: "Сохранён профиль",
  revoked: "Отозвано",
  redeemed: "Принято",
  confirmed: "Подтверждено",
  cancelled: "Отменено",
  preferences_changed: "Изменены предпочтения",
  assigned: "Изменено назначение",
  configured: "Настроено",
  changed: "Изменено",
  started: "Начат чат",
  queued: "Поставлено в очередь",
  sent: "Отправлено",
  uncertain: "Результат не определён",
  session_denied: "Отказ сессии",
  access_denied: "Доступ запрещён",
  rate_denied: "Превышен лимит",
  pending: "Ожидает",
  sending: "Отправляется",
  retry: "Повтор",
  skipped: "Пропущено",
  failed: "Ошибка",
  birthday: "День рождения",
  monthly_summary: "Сводка месяца",
  success: "Успешно",
  denied: "Отказ",
  unknown: "Неизвестно",
  bot: "Бот",
  miniapp: "Mini App",
  system: "Система",
  first_name: "Имя",
  last_name: "Фамилия",
  patronymic: "Отчество",
  birth_day: "День рождения",
  birth_month: "Месяц рождения",
  birth_year: "Год рождения",
  department: "Отдел",
  position: "Должность",
  hired_on: "Дата приёма",
  comment: "Комментарий",
  is_active: "Активен",
  title: "Название",
  url: "Ссылка",
  estimated_cost: "Цена",
  currency: "Валюта",
  role: "Роль",
  employee_id: "Карточка",
  enabled: "Включено",
  days: "Интервалы",
  extra_workday: "Рабочий день",
  timezone: "Часовой пояс",
  send_hour: "Час",
  send_minute: "Минута",
  leap_policy: "29 февраля",
  annual: "Ежегодно",
  starts_on: "Дата",
  starts_at: "Время",
  location: "Место",
};
const displayValue = (v: unknown, known = true): string => {
  if (!known) return "Не сохранено";
  if (v === null || v === undefined) return "Пусто";
  if (typeof v === "boolean") return v ? "Да" : "Нет";
  if (Array.isArray(v))
    return v
      .map((x) =>
        typeof x === "number"
          ? x === 0
            ? "В день"
            : `За ${x} дн.`
          : String(x),
      )
      .join(", ");
  if (typeof v === "string")
    return (
      (
        {
          admin: "Администратор",
          manager: "Менеджер",
          employee: "Сотрудник",
          feb28: "28 февраля",
          mar1: "1 марта",
        } as Record<string, string>
      )[v] || v
    );
  return String(v);
};
const label = (v: string) => names[v] || v;
export const auditLabel = label;
export function Changes({ row }: { row: S["AuditEntry"] }) {
  const before = row.details.before as
    | Record<string, unknown>
    | null
    | undefined;
  const after = row.details.after as Record<string, unknown> | null | undefined;
  const fields = [
    ...new Set([...Object.keys(before || {}), ...Object.keys(after || {})]),
  ];
  return (
    <>
      <p>
        Автор: {row.actor_name || "Неизвестно (историческая запись)"} · ID{" "}
        {row.actor_id ?? "неизвестен"}
      </p>
      <p>
        Роль на момент действия:{" "}
        {row.actor_role
          ? (
              {
                admin: "Администратор",
                manager: "Менеджер",
                employee: "Сотрудник",
              } as Record<string, string>
            )[row.actor_role]
          : "Неизвестно"}
      </p>
      <p>
        Объект: {label(row.entity)} · {row.entity_id} ·{" "}
        {row.object_name || "Имя не сохранено"}
      </p>
      <p>
        Источник: {label(row.source)} · {label(row.result)}
      </p>
      <p>{row.display_date}</p>
      {row.correlation_id && <small>Операция: {row.correlation_id}</small>}
      {!fields.length ? (
        <p>Предыдущие значения не сохранялись.</p>
      ) : (
        fields
          .filter(
            (f) =>
              JSON.stringify(before?.[f] ?? null) !==
              JSON.stringify(after?.[f] ?? null),
          )
          .map((f) => (
            <p key={f}>
              <strong>{label(f)}</strong>:{" "}
              {before === undefined
                ? "не сохранено"
                : displayValue(before?.[f])}{" "}
              →{" "}
              {after === undefined ? "не сохранено" : displayValue(after?.[f])}
            </p>
          ))
      )}
    </>
  );
}
export function Journal() {
  const [paramsAtLaunch] = useSearchParams();
  const [tab, setTab] = useState(
    paramsAtLaunch.get("tab") === "notifications" ? "notifications" : "actions",
  );
  const [page, setPage] = useState(0);
  const [filters, setFilters] = useState({
    q: "",
    start: "",
    end: "",
    actor: "",
    action: "",
    entity: "",
    result: "",
    source: "",
  });
  const [detail, setDetail] = useState<number>();
  const params = new URLSearchParams(
    Object.entries(filters).filter(([, v]) => v),
  );
  params.set("page", String(page));
  const actions = useQuery({
    queryKey: ["audit", filters, page],
    queryFn: ({ signal }) =>
      api<{ items: S["AuditEntry"][]; has_more: boolean }>(
        `/admin/audit?${params}`,
        { signal },
      ),
    enabled: tab === "actions",
  });
  const deliveries = useQuery({
    queryKey: ["notification-log", filters, page],
    queryFn: ({ signal }) => {
      const p = new URLSearchParams(params);
      p.delete("source");
      return api<{ items: S["DeliveryEntry"][]; has_more: boolean }>(
        `/admin/notification-log?${p}`,
        { signal },
      );
    },
    enabled: tab === "notifications",
  });
  const selected = useQuery({
    queryKey: ["audit-detail", detail],
    queryFn: () => api<S["AuditEntry"]>(`/admin/audit/${detail}`),
    enabled: detail !== undefined,
  });
  const update = (name: keyof typeof filters, value: string) => {
    setFilters({ ...filters, [name]: value });
    setPage(0);
    setDetail(undefined);
  };
  return (
    <>
      <PageHeader title="Журнал и аудит" back />
      <div className="segment">
        <button
          aria-pressed={tab === "actions"}
          onClick={() => {
            setTab("actions");
            setPage(0);
            setDetail(undefined);
          }}
        >
          Действия
        </button>
        <button
          aria-pressed={tab === "notifications"}
          onClick={() => {
            setTab("notifications");
            setPage(0);
            setDetail(undefined);
          }}
        >
          Уведомления
        </button>
      </div>
      <Field label="Поиск">
        <input
          value={filters.q}
          maxLength={100}
          onChange={(e) => update("q", e.target.value)}
        />
      </Field>
      <details>
        <summary>Фильтры</summary>
        {(
          [
            "start",
            "end",
            "actor",
            "action",
            "entity",
            "result",
            "source",
          ] as const
        )
          .filter((k) => tab === "actions" || k !== "source")
          .map((field, i) => (
            <Field
              key={field}
              label={
                [
                  "С даты",
                  "По дату",
                  tab === "actions" ? "Автор ID" : "Получатель: аккаунт ID",
                  "Действие / тип",
                  tab === "actions" ? "Объект" : "ID объекта",
                  "Результат",
                  "Источник",
                ][i]
              }
            >
              {field === "entity" && tab === "notifications" ? (
                <input
                  type="number"
                  min="1"
                  value={filters.entity}
                  onChange={(e) => update("entity", e.target.value)}
                />
              ) : ["action", "entity", "result", "source"].includes(field) ? (
                <select
                  value={filters[field]}
                  onChange={(e) => update(field, e.target.value)}
                >
                  <option value="">Все</option>
                  {(field === "source"
                    ? ["bot", "miniapp", "system", "unknown"]
                    : field === "result"
                      ? tab === "actions"
                        ? ["success", "denied", "unknown"]
                        : [
                            "pending",
                            "sending",
                            "retry",
                            "sent",
                            "skipped",
                            "failed",
                          ]
                      : field === "entity"
                        ? tab === "actions"
                          ? [
                              "employee",
                              "user",
                              "invitation",
                              "wishlist",
                              "event",
                              "recipient",
                              "reminders",
                              "calendar",
                              "import",
                              "export",
                              "security",
                              "file_delivery",
                              "manual_broadcast",
                            ]
                          : []
                        : tab === "actions"
                          ? [
                              "created",
                              "updated",
                              "deleted",
                              "archived",
                              "restored",
                              "access_changed",
                              "own_profile_saved",
                              "confirmed",
                              "previewed",
                              "queued",
                              "finished",
                              "cancelled",
                              "expired",
                              "revoked",
                              "redeemed",
                              "configured",
                              "assigned",
                              "session_denied",
                              "access_denied",
                              "rate_denied",
                            ]
                          : ["birthday", "event", "monthly_summary"]
                  ).map((value) => (
                    <option key={value} value={value}>
                      {label(value)}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type={field === "actor" ? "number" : "date"}
                  value={filters[field]}
                  onChange={(e) => update(field, e.target.value)}
                />
              )}
            </Field>
          ))}
        <Button
          variant="secondary"
          onClick={() => {
            setFilters({
              q: "",
              start: "",
              end: "",
              actor: "",
              action: "",
              entity: "",
              result: "",
              source: "",
            });
            setPage(0);
          }}
        >
          Сбросить фильтры
        </Button>
      </details>
      {tab === "actions" ? (
        actions.isPending ? (
          <Skeleton />
        ) : actions.error ? (
          <ErrorState error={actions.error} />
        ) : (
          <>
            <Card>
              {actions.data.items.length ? (
                actions.data.items.map((r) => (
                  <div className="row" key={r.id}>
                    <span>
                      <strong>
                        {label(r.action)} · {label(r.entity)}
                      </strong>
                      <small>
                        {r.actor_name || "Автор неизвестен"} · {label(r.result)}{" "}
                        · {r.display_date}
                      </small>
                    </span>
                    <Button
                      variant="secondary"
                      onClick={() =>
                        setDetail(detail === r.id ? undefined : r.id)
                      }
                    >
                      Детали
                    </Button>
                  </div>
                ))
              ) : (
                <p>Нет записей по выбранным фильтрам</p>
              )}
            </Card>
            <Pager page={page} more={actions.data.has_more} setPage={setPage} />
            {detail !== undefined &&
              (selected.isPending ? (
                <Skeleton />
              ) : selected.error ? (
                <ErrorState error={selected.error} />
              ) : (
                <Card>
                  <h2>Запись {selected.data.id}</h2>
                  <Changes row={selected.data} />
                </Card>
              ))}
          </>
        )
      ) : deliveries.isPending ? (
        <Skeleton />
      ) : deliveries.error ? (
        <ErrorState error={deliveries.error} />
      ) : (
        <>
          <Card>
            {deliveries.data.items.length ? (
              deliveries.data.items.map((r) => (
                <details key={r.id}>
                  <summary>
                    {label(r.kind)} · {label(r.status)} · {r.scheduled_display}
                  </summary>
                  <p>
                    Объект:{" "}
                    {r.object_name
                      ? `Текущее имя: ${r.object_name}`
                      : "Имя не сохранено"}{" "}
                    · {r.event_id ?? r.employee_id ?? "неизвестен"}
                  </p>
                  <p>
                    Получатель: {r.recipient_name || "Имя не сохранено"} ·
                    адресат {r.recipient_id}, аккаунт{" "}
                    {r.recipient_user_id ?? "неизвестен"}
                  </p>
                  <p>План: {r.scheduled_display}</p>
                  <p>
                    Отправлено:{" "}
                    {r.sent_display || "Нет подтверждённого времени"}
                  </p>
                  <p>Попыток: {r.attempts}</p>
                  <p>
                    Причина:{" "}
                    {(r.reason
                      ? (
                          {
                            ux_v2_policy: "Ограничения доступа",
                            delivery_uncertain:
                              "Результат отправки не определён",
                            telegram_rejected: "Telegram отклонил отправку",
                            telegram_api_error: "Ошибка Telegram",
                            unexpected_sender_error: "Ошибка отправителя",
                            employee_inactive: "Карточка неактивна",
                            recipient_ineligible: "Получатель не допущен",
                            birthday_changed: "День рождения изменён",
                            schedule_changed: "Расписание изменено",
                            expired: "Срок истёк",
                            not_due: "Время ещё не наступило",
                            attempts_exhausted: "Попытки исчерпаны",
                            rate_limited: "Лимит Telegram",
                            event_cancelled: "Событие отменено",
                            event_changed: "Событие изменено",
                            recipient_changed: "Получатель изменён",
                          } as Record<string, string>
                        )[r.reason]
                      : null) || "Причина не сохранена или скрыта"}
                  </p>
                  {r.uncertain && (
                    <p>Результат хотя бы одной попытки не определён.</p>
                  )}
                  <p>Связь с аудитом: {r.audit_id ?? "не сохранена"}</p>
                </details>
              ))
            ) : (
              <p>Нет уведомлений по выбранным фильтрам</p>
            )}
          </Card>
          <Pager
            page={page}
            more={deliveries.data.has_more}
            setPage={setPage}
          />
          <small>Статус отправки не подтверждает прочтение сообщения.</small>
        </>
      )}
    </>
  );
}
