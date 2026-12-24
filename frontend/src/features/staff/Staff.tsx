import { invalidateDomain } from "../../lib/invalidation";
import { lazy, useEffect, useRef, useState } from "react";
import {
  Link,
  Navigate,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import {
  ChevronLeft,
  Clipboard,
  Gift,
  Plus,
  UserRound,
  Bell,
  Clock,
  CalendarDays,
  Shield,
  Sheet,
  ScrollText,
  Send,
} from "lucide-react";
import { api, type Employee } from "../../lib/api";
import type { components } from "../../lib/schema";
import { useApp } from "../../lib/context";
import {
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Field,
  Illustration,
  PageHeader,
  Row,
  Skeleton,
  ThemeRow,
  useDirty,
} from "../../components/ui";
const ProfileEditor = lazy(() => import("../profile/Profile").then(m => ({ default: m.ProfileEditor })));
const WishList = lazy(() => import("../wishes/Wishes").then(m => ({ default: m.WishList })));
import { Dashboard } from "./Dashboard";
type Birthday = components["schemas"]["BirthdayOutput"];
type Account = components["schemas"]["UserOutput"];
type PageData<T> = { items: T[]; page: number; has_more: boolean };
export function EmployeeRow({ person, dateOnly = false }: { person: Birthday; dateOnly?: boolean }) {
  return (
    <Link className="row" to={`/staff/employees/${person.id}`}>
      <div className="avatar">
        {person.first_name[0]}
        {person.last_name[0]}
      </div>
      <span>
        <strong>
          {person.first_name} {person.last_name}
        </strong>
        <small>
          {dateOnly ? person.next_birthday.slice(8, 10) + "." + person.next_birthday.slice(5, 7) : person.display_date}
          {person.department ? " · " + person.department : ""}
        </small>
      </span>
      <ChevronLeft style={{ transform: "rotate(180deg)" }} size={18} />
    </Link>
  );
}
export function StaffHome() {
  const query = useQuery({
    queryKey: ["overview"],
    queryFn: () =>
      api<components["schemas"]["OverviewOutput"]>("/staff/overview"),
  });
  if (query.isPending) return <Skeleton />;
  if (query.error)
    return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const [first, ...rest] = query.data.items;
  return (
    <>
      <p className="eyebrow">{query.data.display_date}</p>
      <PageHeader title="Дни рождения" />
      {first ? (
        <Card>
          {first.days_until === 0 && <Illustration cake />}
          <p className="hero-date">
            {first.next_birthday.slice(8, 10)}.{first.next_birthday.slice(5, 7)}
          </p>
          <h2>
            {first.first_name} {first.last_name}
          </h2>
          <p>
            {first.weekday_ru} ·{" "}
            {first.days_until === 0
              ? "Сегодня"
              : `Через ${first.days_until} дн.`}
          </p>
          <Link className="button primary" to={`/staff/employees/${first.id}`}>
            Пожелания
          </Link>
        </Card>
      ) : (
        <EmptyState title="Пока нет сотрудников" text="Добавь первую карточку">
          <Link className="button primary" to="/staff/employees/new">
            Добавить сотрудника
          </Link>
        </EmptyState>
      )}
      {rest.length > 0 && (
        <Card>
          {rest.map((person) => (
            <EmployeeRow key={person.id} person={person} />
          ))}
        </Card>
      )}
      <Link className="text-link" to="/staff/birthdays">
        Все дни рождения
      </Link>
      <Dashboard />
    </>
  );
}
export function Birthdays() {
  const summary = useLocation().pathname.endsWith("/summary");
  const [mode, setMode] = useState(summary ? "month" : "all");
  const [page, setPage] = useState(0);
  const { me } = useApp();
  const [month, setMonth] = useState(me.local_date.slice(0, 7));
  const query = useQuery({
    queryKey: ["birthdays", summary, mode, month, page],
    queryFn: () =>
      api<PageData<Birthday>>(
        `/staff/${summary ? "summary" : "birthdays"}?mode=${mode}&day=${mode !== "month" ? me.local_date : month + "-01"}&page=${page}`,
      ),
  });
  return (
    <>
      <PageHeader title={summary ? "Сводка месяца" : "Дни рождения"} back />
      <div className="segment">
        {!summary && (
          <button aria-pressed={mode === "all"} onClick={() => { setMode("all"); setPage(0); }}>
            Все
          </button>
        )}
        <button
          aria-pressed={mode === "upcoming"}
          onClick={() => {
            setMode("upcoming");
            setPage(0);
          }}
        >
          Ближайшие
        </button>
        <button
          aria-pressed={mode === "month"}
          onClick={() => {
            setMode("month");
            setPage(0);
          }}
        >
          Месяц
        </button>
      </div>
      {mode === "month" && (
        <Field label="Месяц">
          <input
            type="month"
            value={month}
            onChange={(e) => {
              setMonth(e.target.value);
              setPage(0);
            }}
          />
        </Field>
      )}
      {query.isPending ? (
        <Skeleton />
      ) : query.error ? (
        <ErrorState error={query.error} />
      ) : query.data.items.length ? (
        <Card>
          {query.data.items.map((p) => (
            <EmployeeRow key={p.id} person={p} dateOnly={mode === "all"} />
          ))}
        </Card>
      ) : (
        <EmptyState
          title="В этом периоде нет дней рождения"
          text={mode === "all" ? "Добавь карточку сотрудника" : "Выбери другой период"}
        />
      )}
      <Pager
        page={page}
        more={query.data?.has_more || false}
        setPage={setPage}
      />
      {!summary && (
        <Link className="text-link" to="/staff/summary">
          Сводка месяца
        </Link>
      )}
    </>
  );
}
export function Pager({
  page,
  more,
  setPage,
}: {
  page: number;
  more: boolean;
  setPage: (n: number) => void;
}) {
  return (
    <div className="pagination">
      {page > 0 && (
        <Button variant="secondary" onClick={() => setPage(page - 1)}>
          Назад
        </Button>
      )}
      {more && (
        <Button variant="secondary" onClick={() => setPage(page + 1)}>
          Далее
        </Button>
      )}
    </div>
  );
}
export function Employees() {
  const { me } = useApp();
  const cache = useQueryClient();
  const [params, setParams] = useState(
    () => new URLSearchParams(cache.getQueryData<string>(["view-state", "employees"])),
  );
  const raw = params.get("q") || "";
  const [search, setSearch] = useState(raw);
  const page = Math.max(0, Math.min(10000, Number(params.get("page")) || 0));
  const status = params.get("status") || "active";
  const department = params.get("department") || "";
  const sort = params.get("sort") || "name";
  const duplicates = params.get("duplicates") === "true";
  const serialized = params.toString();
  useEffect(() => { cache.setQueryData(["view-state", "employees"], serialized); }, [cache, serialized]);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(raw);
    }, 300);
    return () => clearTimeout(timer);
  }, [raw]);
  const change = (name: string, value: string) => setParams(previous => {
    const p = new URLSearchParams(previous); p.set(name,value); p.set("page","0"); return p;
  });
  const departments = useQuery({queryKey: ["employee-departments"],queryFn: ({signal}) => api<string[]>("/staff/employee-departments",{signal})});
  const query = useQuery({
    queryKey: ["employees", search, status, page, department, sort, duplicates],
    queryFn: ({ signal }) =>
      api<components["schemas"]["EmployeeList"]>(
        `/staff/employees?${new URLSearchParams({q:search,status,page:String(page),sort,duplicates:String(duplicates),...(department?{department}:{})})}`,
        { signal },
      ),
  });
  return (
    <>
      <PageHeader title="Сотрудники" />
      <Link className="text-link" to="/staff/excel">Импорт и экспорт</Link>
      <Field label="Поиск">
        <input
          className="search"
          value={raw}
          placeholder="Имя или фамилия"
          onChange={(e) => change("q",e.target.value)}
          maxLength={100}
        />
      </Field>
      <div className="segment">
        {[
          ["active", "Активные"],
          ["archived", "Архив"],
          ["all", "Все"],
        ].map(([value, label]) => (
          <button
            key={value}
            aria-pressed={status === value}
            onClick={() => change("status",value)}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="filter-grid">
        <Field label="Отдел"><select value={department} onChange={e => change("department",e.target.value)}>
          <option value="">Все отделы</option>
          {department && !departments.data?.includes(department) && <option value={department}>{department}</option>}
          {departments.data?.map(d => <option key={d} value={d}>{d}</option>)}
        </select></Field>
        <Field label="Сортировка"><select value={sort} onChange={e => change("sort",e.target.value)}>
          <option value="name">Фамилия · А—Я</option><option value="name_desc">Фамилия · Я—А</option>
          <option value="department">По отделу</option><option value="hired">Сначала недавно принятые</option>
        </select></Field>
      </div>
      {departments.error && <ErrorState error={departments.error} retry={() => departments.refetch()} />}
      <label><input type="checkbox" checked={duplicates} onChange={e => change("duplicates",String(e.target.checked))} />Возможные дубли</label>
      {duplicates && <p>Совпадают имя, фамилия, день и месяц рождения, включая архив. Проверь карточки вручную.</p>}
      {query.data && <p role="status">Найдено: {query.data.total}</p>}
      {raw !== search && <small role="status">Поиск…</small>}
      {query.isPending ? (
        <Skeleton />
      ) : query.error ? (
        <ErrorState error={query.error} retry={() => query.refetch()} />
      ) : query.data.items.length ? (
        <Card>
          {query.data.items.map((p) => (
            <EmployeeRow person={p} key={p.id} />
          ))}
        </Card>
      ) : (
        <EmptyState
          title="Никого не найдено"
          text="Измени поиск или добавь сотрудника"
        />
      )}
      <Pager
        page={page}
        more={query.data?.has_more || false}
        setPage={(n) => setParams(previous => { const p = new URLSearchParams(previous); p.set("page",String(n)); return p; })}
      />
      <Link className="button primary" to="/staff/employees/new">
        <Plus size={20} />
        Добавить сотрудника
      </Link>
      {me.role === "admin" && (
        <Link className="text-link" to="/staff/invitations/new">
          Пригласить
        </Link>
      )}
    </>
  );
}
export function EmployeeEditor() {
  const { id } = useParams();
  const query = useQuery({
    queryKey: ["employee", id],
    queryFn: () => api<Employee>(`/staff/employees/${id}`),
    enabled: !!id,
  });
  if (id && query.isPending) return <Skeleton />;
  if (query.error) return <ErrorState error={query.error} />;
  return (
    <ProfileEditor
      staff
      person={query.data}
      employeeId={id ? Number(id) : undefined}
    />
  );
}
export function EmployeeCard() {
  const { id } = useParams();
  const { notify, setDirty, me } = useApp();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const query = useQuery({
    queryKey: ["employee", id],
    queryFn: () => api<Employee>(`/staff/employees/${id}`),
  });
  const [action, setAction] = useState<"archive" | "restore" | "delete" | null>(
    null,
  );
  const [token, setDeleteToken] = useState<string>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const request = useRef(crypto.randomUUID());
  if (query.isPending) return <Skeleton />;
  if (query.error) return <ErrorState error={query.error} />;
  const p = query.data;
  const confirm = async () => {
    setBusy(true);
    setError(undefined);
    try {
      if (action === "delete" && !token) {
        const result = await api<{ token: string }>(
          `/staff/employees/${id}/delete-preview`,
          {
            method: "POST",
            body: { version: p.version },
            key: request.current,
          },
        );
        setDeleteToken(result.token);
        return;
      }
      await api(
        `/staff/employees/${id}/${action === "delete" ? "delete-confirm" : action}`,
        {
          method: "POST",
          body: action === "delete" ? { token } : { version: p.version },
          key: request.current,
        },
      );
      setDirty(false);
      setAction(null);
      setDeleteToken(undefined);
      await invalidateDomain(cache, "employees");
      notify("Сохранено");
      if (action === "delete") navigate("/staff/employees");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeader title="Карточка сотрудника" back />
      <Card>
        <div className="avatar large">
          {p.first_name[0]}
          {p.last_name[0]}
        </div>
        <h2>
          {p.first_name} {p.last_name}
          {p.patronymic ? " " + p.patronymic : ""}
        </h2>
        <p>{p.display_date}</p>
        {p.department && <p>{p.department}</p>}
        {p.position && <p>{p.position}</p>}
        {!p.is_active && <strong>В архиве</strong>}
      </Card>
      <h2>Пожелания</h2>
      {p.is_active ? (
        <WishList embedded owner={p.id} />
      ) : (
        <p>Восстанови карточку, чтобы посмотреть пожелания.</p>
      )}
      <Link className="button secondary" to={`/staff/employees/${id}/edit`}>
        Редактировать
      </Link>
      {me.role === "admin" && <Link className="text-link" to={`/staff/employees/${id}/history`}>История изменений</Link>}
      <details>
        <summary>Дополнительно</summary>
        {p.comment && <p>{p.comment}</p>}
        {p.hired_on && <p>Дата приёма: {p.hired_display}</p>}
        {p.can_archive && (
          <Button
            variant="danger"
            onClick={() => {
              setAction(p.is_active ? "archive" : "restore");
              setDeleteToken(undefined);
              request.current = crypto.randomUUID();
            }}
          >
            {p.is_active ? "Архивировать" : "Восстановить"}
          </Button>
        )}
        {p.can_link && (
          <Link className="text-link" to={`/staff/employees/${id}/link`}>
            Связь с аккаунтом
          </Link>
        )}
        {me.role === "admin" && p.is_active && !p.linked_account && (
          <Link
            className="text-link"
            to={`/staff/invitations/new?employee=${id}`}
          >
            Пригласить
          </Link>
        )}
        {p.can_delete && (
          <Button
            variant="danger"
            onClick={() => {
              setAction("delete");
              setDeleteToken(undefined);
              request.current = crypto.randomUUID();
            }}
          >
            Удалить карточку
          </Button>
        )}
      </details>
      {action && (
        <ConfirmDialog
          title={
            action === "delete"
              ? token
                ? "Удалить карточку окончательно?"
                : "Подготовить удаление?"
              : action === "archive"
                ? "Архивировать сотрудника?"
                : "Восстановить сотрудника?"
          }
          onClose={() => {
            setAction(null);
            setDeleteToken(undefined);
          }}
          onConfirm={confirm}
          busy={busy}
        >
          {action === "archive" && (
            <p>
              Связанный аккаунт потеряет доступ. Назначение уведомлений не
              восстановится автоматически.
            </p>
          )}
          {error !== undefined && <ErrorState error={error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
export function InviteEditor() {
  const { me, setDirty } = useApp();
  const [params] = useSearchParams();
  const [role, setRole] = useState("employee");
  const [employee, setEmployee] = useState(params.get("employee") || "");
  const [hours, setHours] = useState("24");
  const [page, setPage] = useState(0);
  const [preview, setPreview] = useState(false);
  const [result, setResult] =
    useState<components["schemas"]["InvitationCreated"]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [copied, setCopied] = useState(false);
  const request = useRef(crypto.randomUUID());
  const choices = useQuery({
    queryKey: ["invite-employees", page],
    queryFn: () =>
      api<PageData<Birthday>>(`/admin/choices/employees?page=${page}`),
    enabled: me.role === "admin",
  });
  useDirty(
    !result && (role !== "employee" || employee !== "" || hours !== "24"),
  );
  if (me.role !== "admin") return <Navigate to="/staff" replace />;
  const create = async () => {
    setBusy(true);
    setError(undefined);
    try {
      const data = await api<components["schemas"]["InvitationCreated"]>(
        "/admin/invitations",
        {
          method: "POST",
          body: {
            role,
            employee_id: employee ? Number(employee) : null,
            hours: Number(hours),
          },
          key: request.current,
        },
      );
      setDirty(false);
      setResult(data);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeader title="Приглашение" back />
      {result ? (
        <Card>
          <h2>Приглашение готово</h2>
          <p>{result.display_expiry}</p>
          <Field label="Одноразовая ссылка">
            <input
              readOnly
              value={result.url}
              onFocus={(e) => e.target.select()}
            />
          </Field>
          <Button
            variant="secondary"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(result.url);
                setCopied(true);
              } catch {
                setCopied(false);
              }
            }}
          >
            <Clipboard size={18} />
            {copied ? "Скопировано" : "Скопировать"}
          </Button>
          <small>Если копирование недоступно, выдели ссылку в поле.</small>
          <Link className="button primary" to="/staff/employees">
            Готово
          </Link>
        </Card>
      ) : preview ? (
        <Card>
          <h2>Проверь приглашение</h2>
          <p>
            Роль:{" "}
            {role === "employee"
              ? "Сотрудник"
              : role === "manager"
                ? "Менеджер"
                : "Администратор"}
          </p>
          <p>
            {employee ? "Связать с выбранной карточкой" : "Создаст профиль сам"}{" "}
            · {hours} ч.
          </p>
          <Button variant="secondary" onClick={() => setPreview(false)}>
            Исправить
          </Button>
          <Button onClick={create} busy={busy}>
            Создать приглашение
          </Button>
        </Card>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            request.current = crypto.randomUUID();
            setPreview(true);
          }}
        >
          <Field label="Роль">
            <select value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="employee">Сотрудник</option>
              <option value="manager">Менеджер</option>
              <option value="admin">Администратор</option>
            </select>
          </Field>
          <Field label="Карточка">
            <select
              value={employee}
              onChange={(e) => setEmployee(e.target.value)}
            >
              <option value="">Создаст профиль сам</option>
              {choices.data?.items.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.first_name} {p.last_name}
                </option>
              ))}
            </select>
          </Field>
          <Pager
            page={page}
            more={choices.data?.has_more || false}
            setPage={setPage}
          />
          <Field label="Срок, часов">
            <input
              type="number"
              min="1"
              max="168"
              value={hours}
              onChange={(e) => setHours(e.target.value)}
              required
            />
          </Field>
          <Button type="submit">Проверить приглашение</Button>
        </form>
      )}
      {error !== undefined && (
        <>
          <ErrorState error={error} />
          <Link className="text-link" to="/staff/access">
            Проверить существующие приглашения
          </Link>
        </>
      )}
    </>
  );
}
export function LinkEditor() {
  const { id } = useParams();
  const { me, notify } = useApp();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<string>();
  const [confirm, setConfirm] = useState(false);
  const userList = useQuery({
    queryKey: ["unlinked", page],
    queryFn: () => api<PageData<Account>>(`/admin/choices/users?page=${page}`),
    enabled: me.role === "admin",
  });
  const person = useQuery({
    queryKey: ["employee", id],
    queryFn: () => api<Employee>(`/staff/employees/${id}`),
  });
  const mutation = useMutation({
    mutationFn: () =>
      api(`/staff/employees/${id}/link`, {
        method: "POST",
        body: { telegram_id: selected || null, version: person.data!.version },
        key: crypto.randomUUID(),
      }),
    onSuccess: async () => {
      await invalidateDomain(cache, "employees");
      notify("Связь изменена");
      navigate(`/staff/employees/${id}`);
    },
  });
  if (me.role !== "admin") return <Navigate to="/staff" replace />;
  return (
    <>
      <PageHeader title="Связь с аккаунтом" back />
      {person.isPending || userList.isPending ? (
        <Skeleton />
      ) : person.error || userList.error ? (
        <ErrorState error={person.error || userList.error} />
      ) : (
        <>
          <Field label="Аккаунт">
            <select
              value={selected ?? person.data.linked_account ?? ""}
              onChange={(e) => setSelected(e.target.value)}
            >
              <option value="">Отвязать аккаунт</option>
              {person.data.linked_account && (
                <option value={person.data.linked_account}>
                  Текущий аккаунт
                </option>
              )}
              {userList.data.items.map((user) => (
                <option value={user.id} key={user.id}>
                  {user.name}
                </option>
              ))}
            </select>
          </Field>
          <Pager page={page} more={userList.data.has_more} setPage={setPage} />
          <Button
            disabled={selected === undefined}
            onClick={() => setConfirm(true)}
          >
            Проверить связь
          </Button>
        </>
      )}
      {confirm && (
        <ConfirmDialog
          title="Изменить связь?"
          onClose={() => setConfirm(false)}
          onConfirm={() => mutation.mutate()}
          busy={mutation.isPending}
        >
          <p>
            Прежние сессии будут отозваны. При отвязке доступ аккаунта
            отключается.
          </p>
          {mutation.error && <ErrorState error={mutation.error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
export function SettingsHome() {
  const { me, logout } = useApp();
  return (
    <>
      <PageHeader title="Настройки" />
      <Card>
        {me.capabilities.includes("profile") && (
          <>
            <Row title="Мой профиль" icon={<UserRound />} to="/profile" />
            <Row title="Мои пожелания" to="/wishes" icon={<Gift />} />
          </>
        )}
        <ThemeRow />
        {me.capabilities.includes("notifications") && (
          <Row
            title="Мои уведомления"
            icon={<Bell />}
            to="/staff/notifications"
          />
        )}
        {me.role === "admin" ? (
          <>
            <Row title="Получатели" icon={<Send />} to="/staff/recipients" />
            <Row title="Рассылка" icon={<Send />} to="/staff/broadcasts" />
            <Row title="Расписание" icon={<Clock />} to="/staff/schedule" />
            <Row
              title="Рабочие дни"
              icon={<CalendarDays />}
              to="/staff/workdays"
            />
            <Row title="Доступ" to="/staff/access" icon={<Shield />} />
            <Row title="Импорт и экспорт" icon={<Sheet />} to="/staff/excel" />
            <Row
              title="Журнал и аудит"
              icon={<ScrollText />}
              to="/staff/journal"
            />
          </>
        ) : (
          <Row title="Импорт и экспорт" icon={<Sheet />} to="/staff/excel" />
        )}
        <Button variant="secondary" onClick={logout}>
          Выйти
        </Button>
      </Card>
    </>
  );
}
