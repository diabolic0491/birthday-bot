import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { api, download } from "../../lib/api";
import type { components } from "../../lib/schema";
import { useApp } from "../../lib/context";
import {
  Button,
  Card,
  ConfirmDialog,
  ErrorState,
  Field,
  PageHeader,
  Skeleton,
  useDirty,
} from "../../components/ui";
import { Pager } from "../staff/Staff";
import { Intervals } from "../calendar/Calendar";
type Schema = components["schemas"];
type PageData<T> = { items: T[]; page: number; has_more: boolean };
function useSave(path: string, onDone?: () => void) {
  const cache = useQueryClient();
  const { notify, setDirty } = useApp();
  const key = useRef({ payload: "", value: crypto.randomUUID() });
  return useMutation({
    mutationFn: (body: unknown) => {
      const payload = JSON.stringify(body);
      if (key.current.payload !== payload)
        key.current = { payload, value: crypto.randomUUID() };
      return api(path, { method: "PUT", body, key: key.current.value });
    },
    onSuccess: async () => {
      setDirty(false);
      await cache.invalidateQueries();
      notify("Сохранено");
      onDone?.();
    },
  });
}
export function Notifications() {
  const q = useQuery({
    queryKey: ["preferences"],
    queryFn: () => api<Schema["PreferencesOutput"]>("/me/notifications"),
  });
  if (q.isPending) return <Skeleton />;
  if (q.error) return <ErrorState error={q.error} />;
  return <Preferences initial={q.data} />;
}
function Preferences({ initial }: { initial: Schema["PreferencesOutput"] }) {
  const [enabled, setEnabled] = useState(initial.enabled);
  const [extra, setExtra] = useState(initial.extra);
  const [days, setDays] = useState(initial.days);
  const [saved, setSaved] = useState(initial);
  const values = { enabled, extra, days };
  useDirty(JSON.stringify(values) !== JSON.stringify(saved));
  const mutation = useSave("/me/notifications", () => setSaved(values));
  return (
    <>
      <PageHeader title="Мои уведомления" back />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate(values);
        }}
      >
        <label>
          <input
            type="checkbox"
            checked={enabled}
            onChange={(e) => setEnabled(e.target.checked)}
          />{" "}
          Получать напоминания
        </label>
        <Intervals days={days} setDays={setDays} />
        <label>
          <input
            type="checkbox"
            checked={extra}
            onChange={(e) => setExtra(e.target.checked)}
          />{" "}
          Дополнительно в рабочий день
        </label>
        <Button type="submit" busy={mutation.isPending}>
          Сохранить
        </Button>
        {mutation.error && <ErrorState error={mutation.error} />}
      </form>
    </>
  );
}
export function Schedule() {
  const q = useQuery({
    queryKey: ["schedule"],
    queryFn: () =>
      api<Schema["SettingsOutput"]>("/admin/notification-settings"),
  });
  if (q.isPending) return <Skeleton />;
  if (q.error) return <ErrorState error={q.error} />;
  return <ScheduleForm key={q.data.revision} initial={q.data} />;
}
function ScheduleForm({ initial }: { initial: Schema["SettingsOutput"] }) {
  const [timezone, setZone] = useState(initial.timezone);
  const [clock, setClock] = useState(
    `${String(initial.hour).padStart(2, "0")}:${String(initial.minute).padStart(2, "0")}`,
  );
  const [policy, setPolicy] = useState(initial.policy);
  const [confirm, setConfirm] = useState(false);
  const body = {
    timezone,
    hour: Number(clock.split(":")[0]),
    minute: Number(clock.split(":")[1]),
    policy,
    revision: initial.revision,
  };
  useDirty(
    timezone !== initial.timezone ||
      policy !== initial.policy ||
      body.hour !== initial.hour ||
      body.minute !== initial.minute,
  );
  const mutation = useSave("/admin/notification-settings", () =>
    setConfirm(false),
  );
  return (
    <>
      <PageHeader title="Расписание" back />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setConfirm(true);
        }}
      >
        <Field label="Часовой пояс">
          <input
            value={timezone}
            onChange={(e) => setZone(e.target.value)}
            required
            maxLength={100}
          />
        </Field>
        <Field label="Время отправки">
          <input
            type="time"
            required
            value={clock}
            onChange={(e) => setClock(e.target.value)}
          />
        </Field>
        <Field label="29 февраля">
          <select value={policy} onChange={(e) => setPolicy(e.target.value)}>
            <option value="feb28">28 февраля</option>
            <option value="mar1">1 марта</option>
          </select>
        </Field>
        <Button type="submit">Проверить расписание</Button>
      </form>
      {confirm && (
        <ConfirmDialog
          title="Изменить расписание?"
          onClose={() => setConfirm(false)}
          onConfirm={() => mutation.mutate(body)}
          busy={mutation.isPending}
        >
          <p>
            {clock} · {timezone}
          </p>
          {mutation.error && <ErrorState error={mutation.error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
export function Workdays() {
  const { me } = useApp();
  const [year, setYear] = useState(Number(me.local_date.slice(0, 4)));
  const [page, setPage] = useState(0);
  const [day, setDay] = useState(me.local_date);
  const [working, setWorking] = useState("false");
  const [confirm, setConfirm] = useState(false);
  const q = useQuery({
    queryKey: ["workdays", year, page],
    queryFn: () =>
      api<PageData<Schema["WorkdayOutput"]>>(
        `/admin/workdays?year=${year}&page=${page}`,
      ),
  });
  const mutation = useSave("/admin/workdays", () => setConfirm(false));
  return (
    <>
      <PageHeader title="Рабочие дни" back />
      <Field label="Год">
        <input
          type="number"
          min="1970"
          max="9998"
          value={year}
          onChange={(e) => {
            setYear(Number(e.target.value));
            setPage(0);
          }}
        />
      </Field>
      {q.isPending ? (
        <Skeleton />
      ) : q.error ? (
        <ErrorState error={q.error} />
      ) : (
        <Card>
          {q.data.items.length ? (
            q.data.items.map((d) => (
              <p key={d.day}>
                {d.display_date} · {d.working ? "рабочий" : "выходной"}
              </p>
            ))
          ) : (
            <p>Используются обычные рабочие дни</p>
          )}
        </Card>
      )}
      <Pager page={page} more={q.data?.has_more || false} setPage={setPage} />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setConfirm(true);
        }}
      >
        <Field label="Дата">
          <input
            type="date"
            value={day}
            required
            onChange={(e) => setDay(e.target.value)}
          />
        </Field>
        <Field label="Правило дня">
          <select value={working} onChange={(e) => setWorking(e.target.value)}>
            <option value="false">Выходной</option>
            <option value="true">Рабочий</option>
            <option value="default">По умолчанию</option>
          </select>
        </Field>
        <Button type="submit">Изменить день</Button>
      </form>
      {confirm && (
        <ConfirmDialog
          title="Изменить правило дня?"
          onClose={() => setConfirm(false)}
          onConfirm={() =>
            mutation.mutate({
              day,
              working: working === "default" ? null : working === "true",
            })
          }
          busy={mutation.isPending}
        >
          {mutation.error && <ErrorState error={mutation.error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
export function Access() {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const [invPage, setInvPage] = useState(0);
  const [target, setTarget] = useState<Schema["UserOutput"]>();
  const [role, setRole] = useState("employee");
  const [active, setActive] = useState(true);
  const [revoke, setRevoke] = useState<number>();
  const cache = useQueryClient();
  const { notify } = useApp();
  const key = useRef(crypto.randomUUID());
  const users = useQuery({
    queryKey: ["users", q, page],
    queryFn: ({ signal }) =>
      api<PageData<Schema["UserOutput"]>>(
        `/admin/users?q=${encodeURIComponent(q)}&page=${page}`,
        { signal },
      ),
  });
  const invitations = useQuery({
    queryKey: ["invitations", invPage],
    queryFn: () =>
      api<PageData<Schema["InvitationOutput"]>>(
        `/admin/invitations?page=${invPage}`,
      ),
  });
  const mutation = useMutation({
    mutationFn: () =>
      target
        ? api(`/admin/users/${target.id}`, {
            method: "PATCH",
            body: { role, active, revision: target.revision },
            key: key.current,
          })
        : api(`/admin/invitations/${revoke}/revoke`, {
            method: "POST",
            key: key.current,
          }),
    onSuccess: async () => {
      setTarget(undefined);
      setRevoke(undefined);
      await cache.invalidateQueries();
      notify("Сохранено");
    },
  });
  return (
    <>
      <PageHeader title="Доступ" back />
      <Field label="Поиск пользователей">
        <input
          value={q}
          maxLength={100}
          onChange={(e) => {
            setQ(e.target.value);
            setPage(0);
          }}
        />
      </Field>
      {users.isPending ? (
        <Skeleton />
      ) : users.error ? (
        <ErrorState error={users.error} />
      ) : (
        <Card>
          {users.data.items.map((user) => (
            <div className="row" key={user.id}>
              <span>
                <strong>{user.name}</strong>
                <small>
                  {
                    (
                      {
                        employee: "Сотрудник",
                        manager: "Менеджер",
                        admin: "Администратор",
                      } as Record<string, string>
                    )[user.role]
                  }{" "}
                  · {user.active ? "доступ открыт" : "заблокирован"}
                </small>
              </span>
              <Button
                variant="secondary"
                onClick={() => {
                  setTarget(user);
                  setRole(user.role);
                  setActive(user.active);
                  key.current = crypto.randomUUID();
                  mutation.reset();
                }}
              >
                Изменить
              </Button>
            </div>
          ))}
        </Card>
      )}
      <Pager
        page={page}
        more={users.data?.has_more || false}
        setPage={setPage}
      />
      <h2>Приглашения</h2>
      {invitations.isPending ? (
        <Skeleton />
      ) : invitations.error ? (
        <ErrorState error={invitations.error} />
      ) : (
        <Card>
          {invitations.data.items.length ? (
            invitations.data.items.map((inv) => (
              <div className="row" key={inv.id}>
                <span>
                  <strong>
                    {inv.role === "employee"
                      ? "Сотрудник"
                      : inv.role === "manager"
                        ? "Менеджер"
                        : "Администратор"}
                  </strong>
                  <small>
                    {inv.display_expiry} ·{" "}
                    {
                      (
                        {
                          active: "действует",
                          used: "использовано",
                          revoked: "отозвано",
                          expired: "истекло",
                        } as Record<string, string>
                      )[inv.status]
                    }
                  </small>
                </span>
                {inv.status === "active" && (
                  <Button
                    variant="danger"
                    onClick={() => {
                      setRevoke(inv.id);
                      key.current = crypto.randomUUID();
                      mutation.reset();
                    }}
                  >
                    Отозвать
                  </Button>
                )}
              </div>
            ))
          ) : (
            <p>Нет приглашений</p>
          )}
        </Card>
      )}
      <Pager
        page={invPage}
        more={invitations.data?.has_more || false}
        setPage={setInvPage}
      />
      <Link className="button primary" to="/staff/invitations/new">
        Создать приглашение
      </Link>
      {(target || revoke !== undefined) && (
        <ConfirmDialog
          title={target ? "Изменить доступ?" : "Отозвать приглашение?"}
          onClose={() => {
            setTarget(undefined);
            setRevoke(undefined);
          }}
          onConfirm={() => mutation.mutate()}
          busy={mutation.isPending}
        >
          {target && (
            <>
              <Field label="Роль">
                <select
                  value={role}
                  onChange={(e) => {
                    setRole(e.target.value);
                    key.current = crypto.randomUUID();
                  }}
                >
                  <option value="employee">Сотрудник</option>
                  <option value="manager">Менеджер</option>
                  <option value="admin">Администратор</option>
                </select>
              </Field>
              <label>
                <input
                  type="checkbox"
                  checked={active}
                  onChange={(e) => {
                    setActive(e.target.checked);
                    key.current = crypto.randomUUID();
                  }}
                />{" "}
                Доступ открыт
              </label>
              <p>
                Сессии будут отозваны. После понижения роли назначение
                уведомлений потребуется выдать заново.
              </p>
            </>
          )}
          {mutation.error && <ErrorState error={mutation.error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
export function Recipients() {
  const [page, setPage] = useState(0);
  const [target, setTarget] = useState<Schema["UserOutput"]>();
  const query = useQuery({
    queryKey: ["staff-users", page],
    queryFn: () =>
      api<PageData<Schema["UserOutput"]>>(`/staff/choices/users?page=${page}`),
  });
  const mutation = useSave("/admin/recipients/" + target?.id, () =>
    setTarget(undefined),
  );
  return (
    <>
      <PageHeader title="Получатели" back />
      {query.isPending ? (
        <Skeleton />
      ) : query.error ? (
        <ErrorState error={query.error} />
      ) : (
        <Card>
          {query.data.items.map((u) => (
            <div className="row" key={u.id}>
              <span>
                <strong>{u.name}</strong>
                <small>
                  {u.assigned
                    ? "Назначен"
                    : u.started
                      ? "Не назначен"
                      : "Сначала открыть личный чат бота"}
                </small>
              </span>
              <Button
                variant="secondary"
                disabled={!u.started}
                onClick={() => {
                  setTarget(u);
                  mutation.reset();
                }}
              >
                {u.assigned ? "Отключить" : "Назначить"}
              </Button>
            </div>
          ))}
        </Card>
      )}
      <Pager
        page={page}
        more={query.data?.has_more || false}
        setPage={setPage}
      />
      {target && (
        <ConfirmDialog
          title={
            target.assigned ? "Отключить уведомления?" : "Назначить получателя?"
          }
          onClose={() => setTarget(undefined)}
          onConfirm={() => mutation.mutate({ enabled: !target.assigned })}
          busy={mutation.isPending}
        >
          <p>{target.name}</p>
          {mutation.error && <ErrorState error={mutation.error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
const labels: Record<string, string> = {
  birthday: "День рождения",
  event: "Событие",
  monthly_summary: "Сводка месяца",
  employee: "Сотрудник",
  recipient: "Получатель",
  invitation: "Приглашение",
  access: "Доступ",
  user: "Аккаунт",
  import: "Импорт",
  export: "Экспорт",
  calendar: "Календарь",
  reminders: "Расписание",
  wishlist: "Пожелание",
  wishlist_item: "Пожелание",
};
const statuses: Record<string, string> = {
  pending: "Ожидает",
  sending: "Отправляется",
  retry: "Повтор",
  sent: "Отправлено",
  skipped: "Пропущено",
  failed: "Ошибка",
  created: "Создано",
  updated: "Обновлено",
  cancelled: "Отменено",
  changed: "Изменено",
  configured: "Настроено",
  confirmed: "Подтверждено",
  assigned: "Назначение изменено",
  preferences_changed: "Предпочтения изменены",
  started: "Начат чат",
  deleted: "Удалено",
  revoked: "Отозвано",
  redeemed: "Принято",
  role_changed: "Роль изменена",
  access_changed: "Доступ изменён",
};
export function Journal() {
  const [kind, setKind] = useState("notifications");
  const [page, setPage] = useState(0);
  const q = useQuery({
    queryKey: ["journal", kind, page],
    queryFn: () =>
      api<PageData<Schema["JournalOutput"]>>(
        `/admin/journal?kind=${kind}&page=${page}`,
      ),
  });
  return (
    <>
      <PageHeader title="Журнал и аудит" back />
      <div className="segment">
        {[
          ["notifications", "Уведомления"],
          ["audit", "Аудит"],
        ].map(([value, label]) => (
          <button
            key={value}
            aria-pressed={kind === value}
            onClick={() => {
              setKind(value);
              setPage(0);
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {q.isPending ? (
        <Skeleton />
      ) : q.error ? (
        <ErrorState error={q.error} />
      ) : (
        <Card>
          {q.data.items.length ? (
            q.data.items.map((r) => (
              <div className="row" key={r.id}>
                <span>
                  <strong>
                    {labels[r.label] || "Действие"} ·{" "}
                    {statuses[r.status] || "Изменено"}
                  </strong>
                  <small>{r.display_date}</small>
                </span>
              </div>
            ))
          ) : (
            <p>Пока нет записей</p>
          )}
        </Card>
      )}
      <Pager page={page} more={q.data?.has_more || false} setPage={setPage} />
    </>
  );
}
export function Excel() {
  const { me, notify } = useApp();
  const cache = useQueryClient();
  const [result, setResult] = useState<Schema["ImportOutput"]>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File>();
  const [month, setMonth] = useState(me.local_date.slice(0, 7));
  const [kind, setKind] = useState("employees");
  const [confirm, setConfirm] = useState(false);
  const request = useRef(crypto.randomUUID());
  const [action, setAction] = useState<"confirm" | "cancel">("confirm");
  useDirty(!!file || !!result?.token);
  const { setDirty } = useApp();
  const run = async (operation: "upload" | "resume" | "confirm" | "cancel") => {
    setBusy(true);
    setError(undefined);
    try {
      if (operation === "upload") {
        if (
          !file ||
          !file.name.toLowerCase().endsWith(".xlsx") ||
          file.size > 2 * 1024 * 1024
        )
          throw new Error("Выбери .xlsx не больше 2 МБ.");
        const body = new FormData();
        body.append("file", file);
        setResult(
          await api<Schema["ImportOutput"]>("/staff/excel/import/preview", {
            method: "POST",
            body,
            key: request.current,
          }),
        );
        setFile(undefined);
        request.current = crypto.randomUUID();
      } else if (operation === "resume") {
        setResult(
          await api<Schema["ImportOutput"]>("/staff/excel/import/resume", {
            method: "POST",
            key: crypto.randomUUID(),
          }),
        );
      } else {
        const response = await api<Schema["ImportResult"]>(
          "/staff/excel/import/" + operation,
          {
            method: "POST",
            body: { token: result?.token },
            key: request.current,
          },
        );
        setResult(undefined);
        setConfirm(false);
        setDirty(false);
        request.current = crypto.randomUUID();
        await cache.invalidateQueries();
        notify(
          operation === "cancel"
            ? "Импорт отменён"
            : response.count === null
              ? "Импорт уже выполнен"
              : `Добавлено: ${response.count}`,
        );
      }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const get = async (path: string) => {
    setBusy(true);
    setError(undefined);
    try {
      await download(path);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeader title="Excel" back />
      <Button
        variant="secondary"
        busy={busy}
        onClick={() => get("/staff/excel/template")}
      >
        Скачать шаблон
      </Button>
      {result ? (
        <Card>
          <h2>Проверка файла</h2>
          <p>Строк: {result.count}</p>
          {result.names.map((n) => (
            <p key={n}>{n}</p>
          ))}
          {result.errors.map((e, i) => (
            <p className="error-text" key={i}>
              {e}
            </p>
          ))}
          {result.token ? (
            <>
              <p>Подтверждение действует 15 минут.</p>
              <Button
                busy={busy}
                onClick={() => {
                  setAction("confirm");
                  setConfirm(true);
                }}
              >
                Проверить импорт
              </Button>
              <Button
                variant="danger"
                disabled={busy}
                onClick={() => {
                  setAction("cancel");
                  setConfirm(true);
                }}
              >
                Отменить импорт
              </Button>
            </>
          ) : (
            <Button variant="secondary" onClick={() => setResult(undefined)}>
              Выбрать другой файл
            </Button>
          )}
        </Card>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void run("upload");
          }}
        >
          <Field label="Файл сотрудников">
            <input
              type="file"
              accept=".xlsx"
              onChange={(e) => {
                setFile(e.target.files?.[0]);
                request.current = crypto.randomUUID();
              }}
            />
          </Field>
          <small>До 2 МБ, 1000 строк, один лист.</small>
          <Button type="submit" disabled={!file} busy={busy}>
            Проверить файл
          </Button>
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => run("resume")}
          >
            Продолжить незавершённый импорт
          </Button>
        </form>
      )}
      {me.role === "admin" && (
        <details>
          <summary>Экспорт</summary>
          <Field label="Что скачать">
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="employees">Сотрудники</option>
              <option value="events">События</option>
              <option value="calendar">Календарь</option>
            </select>
          </Field>
          {kind === "calendar" && (
            <Field label="Месяц">
              <input
                type="month"
                value={month}
                onChange={(e) => setMonth(e.target.value)}
              />
            </Field>
          )}
          <Button
            variant="secondary"
            busy={busy}
            onClick={() =>
              get(
                `/admin/excel/export/${kind}${kind === "calendar" ? "?month=" + month + "-01" : ""}`,
              )
            }
          >
            Скачать Excel
          </Button>
        </details>
      )}
      <small>
        Если скачивание не поддерживается, открой приватный Excel-диалог в чате.
      </small>
      <a className="text-link" href={`https://t.me/${me.bot_username}`}>
        Открыть чат бота
      </a>
      {error !== undefined && <ErrorState error={error} />}{" "}
      {confirm && (
        <ConfirmDialog
          title={
            action === "confirm"
              ? "Импортировать сотрудников?"
              : "Отменить импорт?"
          }
          onClose={() => setConfirm(false)}
          onConfirm={() => run(action)}
          busy={busy}
        >
          <p>{result?.count} строк</p>
          {error !== undefined && <ErrorState error={error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
