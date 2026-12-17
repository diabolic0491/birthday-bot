import { invalidateDomain } from "../../lib/invalidation";
import { useRef, useState } from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { ChevronLeft, ChevronRight, Plus } from "lucide-react";
import { api } from "../../lib/api";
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
type CalendarData = components["schemas"]["CalendarOutput"];
type EventData = components["schemas"]["EventOutput"];
type Choice = components["schemas"]["RecipientOutput"];
export function Calendar() {
  const { me } = useApp();
  const [params, setParams] = useSearchParams();
  const month = params.get("month") || me.local_date;
  const selected = params.get("selected") || "";
  const kind = params.get("kind") || "all";
  const page = Number(params.get("page") || 0);
  const query = useQuery({
    queryKey: ["calendar", month, selected, kind, page],
    queryFn: ({ signal }) =>
      api<CalendarData>(
        `/staff/calendar?day=${month}&kind=${kind}&page=${page}${selected ? "&selected=" + selected : ""}`,
        { signal },
      ),
  });
  const change = (values: Record<string, string>) =>
    setParams({ ...Object.fromEntries(params), ...values });
  return (
    <>
      <PageHeader title="Календарь" />
      {query.isPending ? (
        <Skeleton />
      ) : query.error ? (
        <ErrorState error={query.error} retry={() => query.refetch()} />
      ) : (
        <>
          <div className="month-heading">
            <button
              className="icon-button"
              aria-label="Предыдущий месяц"
              onClick={() =>
                change({ month: query.data.previous, selected: "", page: "0" })
              }
            >
              <ChevronLeft />
            </button>
            <h2>{query.data.title}</h2>
            <button
              className="icon-button"
              aria-label="Следующий месяц"
              onClick={() =>
                change({ month: query.data.following, selected: "", page: "0" })
              }
            >
              <ChevronRight />
            </button>
          </div>
          <div className="calendar-grid" aria-label={query.data.title}>
            {["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map((d) => (
              <small key={d}>{d}</small>
            ))}
            {Array.from(
              { length: query.data.days[0]?.weekday || 0 },
              (_, i) => (
                <span key={"blank" + i} />
              ),
            )}
            {query.data.days.map((d) => (
              <button
                key={d.day}
                className={`${!d.working ? "weekend" : ""} ${d.has_birthday || d.has_event ? "has-entry" : ""}`}
                aria-label={`${d.display_date}, ${d.working ? "рабочий" : "выходной"}${d.has_birthday ? ", день рождения" : ""}${d.has_event ? ", событие" : ""}`}
                aria-pressed={selected === d.day}
                onClick={() =>
                  change({
                    selected: selected === d.day ? "" : d.day,
                    page: "0",
                  })
                }
              >
                {d.number}
              </button>
            ))}
          </div>
          <Button
            variant="secondary"
            onClick={() =>
              change({
                month: query.data.today,
                selected: query.data.today,
                page: "0",
              })
            }
          >
            Сегодня
          </Button>
          <div className="segment">
            {[
              ["all", "Все"],
              ["birthdays", "Дни рождения"],
              ["events", "События"],
            ].map(([value, label]) => (
              <button
                key={value}
                aria-pressed={kind === value}
                onClick={() => change({ kind: value, page: "0" })}
              >
                {label}
              </button>
            ))}
          </div>
          {selected && (
            <Button
              variant="secondary"
              onClick={() => change({ selected: "", page: "0" })}
            >
              Весь месяц
            </Button>
          )}
          {query.data.entries.length ? (
            <Card>
              {query.data.entries.map((e, i) => (
                <Link
                  className="row"
                  key={i}
                  to={
                    e.event_id
                      ? `/staff/events/${e.event_id}`
                      : `/staff/employees/${e.employee_id}`
                  }
                >
                  <span>
                    <strong>{e.title}</strong>
                    <small>
                      {e.display_date}
                      {e.starts_at ? " · " + e.starts_at : ""}
                      {e.location ? " · " + e.location : ""}
                    </small>
                  </span>
                  <ChevronRight size={20} />
                </Link>
              ))}
            </Card>
          ) : (
            <Card>
              <p>В этом периоде нет записей</p>
            </Card>
          )}
          <Pager
            page={page}
            more={query.data.has_more}
            setPage={(n) => change({ page: String(n) })}
          />
        </>
      )}
      <Link
        className="button primary"
        to={`/staff/events/new?day=${selected || me.local_date}`}
      >
        <Plus size={20} />
        Добавить событие
      </Link>
    </>
  );
}
export function EventCard() {
  const { id } = useParams();
  const { notify } = useApp();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const [confirm, setConfirm] = useState(false);
  const key = useRef(crypto.randomUUID());
  const query = useQuery({
    queryKey: ["event", id],
    queryFn: () => api<EventData>(`/staff/events/${id}`),
  });
  const mutation = useMutation({
    mutationFn: () =>
      api(`/staff/events/${id}/cancel`, {
        method: "POST",
        body: { version: query.data!.version },
        key: key.current,
      }),
    onSuccess: async () => {
      await invalidateDomain(cache, "calendar");
      notify("Событие отменено");
      navigate("/staff/calendar");
    },
  });
  if (query.isPending) return <Skeleton />;
  if (query.error) return <ErrorState error={query.error} />;
  const e = query.data;
  return (
    <>
      <PageHeader title="Событие" back />
      <Card>
        <h2>{e.title}</h2>
        <p>
          {e.display_date}
          {e.starts_at ? " · " + e.starts_at : ""}
        </p>
        {e.location && <p>{e.location}</p>}
        <p>{e.annual ? "Ежегодно" : "Разовое событие"}</p>
        <p>Ответственный: {e.responsible_name}</p>
        <p>
          Получатели: {e.audience.join(", ") || "Нет действующих назначений"}
        </p>
        <p>
          Напоминания:{" "}
          {e.days.map((d) => (d === 0 ? "в день" : `за ${d} дн.`)).join(", ") ||
            "выключены"}
        </p>
      </Card>
      <Link className="button primary" to={`/staff/events/${id}/edit`}>
        Редактировать
      </Link>
      <Button variant="danger" onClick={() => setConfirm(true)}>
        Отменить событие
      </Button>
      {confirm && (
        <ConfirmDialog
          title="Отменить событие?"
          busy={mutation.isPending}
          onClose={() => setConfirm(false)}
          onConfirm={() => mutation.mutate()}
        >
          {mutation.error && <ErrorState error={mutation.error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
const eventSchema = z.object({
  title: z.string().trim().min(1, "Введи название").max(160),
  starts_on: z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "Выбери дату"),
  starts_at: z.string(),
  location: z.string().max(160),
  annual: z.boolean(),
  responsible: z.string(),
  all: z.boolean(),
});
type Values = z.infer<typeof eventSchema>;
export function EventEditor() {
  const { id } = useParams();
  const { me } = useApp();
  const [params] = useSearchParams();
  const query = useQuery({
    queryKey: ["event", id],
    queryFn: () => api<EventData>(`/staff/events/${id}`),
    enabled: !!id,
  });
  if (id && query.isPending) return <Skeleton />;
  if (query.error) return <ErrorState error={query.error} />;
  return (
    <EventFields
      key={id || "new"}
      initial={query.data}
      day={params.get("day") || me.local_date}
    />
  );
}
function EventFields({ initial, day }: { initial?: EventData; day: string }) {
  const [snapshot, setSnapshot] = useState(initial);
  const [preview, setPreview] = useState(false);
  const [days, setDays] = useState(initial?.days || [7, 3, 1, 0]);
  const [recipients, setRecipients] = useState(initial?.recipients || []);
  const { notify, setDirty } = useApp();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const choice = useQuery({
    queryKey: ["audience"],
    queryFn: () => api<Choice[]>("/staff/choices/recipients"),
  });
  const defaults = (e?: EventData): Values => ({
    title: e?.title || "",
    starts_on: e?.starts_on || day,
    starts_at: e?.starts_at || "",
    location: e?.location || "",
    annual: e?.annual || false,
    responsible: e?.responsible || "",
    all: e?.recipients === null || !e,
  });
  const form = useForm<Values>({
    resolver: zodResolver(eventSchema),
    defaultValues: defaults(snapshot),
  });
  const values = useWatch({ control: form.control }) as Values;
  const datePreview = useQuery({
    queryKey: ["date", values.starts_on],
    queryFn: () =>
      api<{ display_date: string }>("/staff/date?day=" + values.starts_on),
    enabled: preview && !!values.starts_on,
  });
  useDirty(
    form.formState.isDirty ||
      JSON.stringify(days) !== JSON.stringify(snapshot?.days || [7, 3, 1, 0]) ||
      JSON.stringify(recipients) !== JSON.stringify(snapshot?.recipients || []),
  );
  const key = useRef({ payload: "", value: crypto.randomUUID() });
  const mutation = useMutation({
    mutationFn: async () => {
      const body = {
        ...form.getValues(),
        starts_at: values.starts_at || null,
        location: values.location || null,
        responsible: values.responsible || null,
        recipients: values.all ? null : recipients,
        days,
        ...(snapshot ? { version: snapshot.version } : {}),
      };
      delete (body as Partial<Values>).all;
      const payload = JSON.stringify(body);
      if (key.current.payload !== payload)
        key.current = { payload, value: crypto.randomUUID() };
      return api<EventData>(
        `/staff/events${snapshot ? "/" + snapshot.id : ""}`,
        { method: snapshot ? "PUT" : "POST", body, key: key.current.value },
      );
    },
    onSuccess: async (e) => {
      setDirty(false);
      await invalidateDomain(cache, "calendar");
      notify("Событие сохранено");
      navigate(`/staff/events/${e.id}`, { replace: true });
    },
  });
  const reload = async () => {
    if (!snapshot) return;
    const fresh = await api<EventData>(`/staff/events/${snapshot.id}`);
    setSnapshot(fresh);
    form.reset(defaults(fresh));
    setDays(fresh.days);
    setRecipients(fresh.recipients || []);
    setPreview(false);
    mutation.reset();
  };
  return (
    <>
      <PageHeader
        title={snapshot ? "Редактировать событие" : "Новое событие"}
        back
      />
      {preview ? (
        <Card>
          <h2>{values.title}</h2>
          <p>
            {datePreview.data?.display_date}
            {values.starts_at ? " · " + values.starts_at : ""}
          </p>
          {datePreview.error && <ErrorState error={datePreview.error} />}
          <p>
            Напоминания:{" "}
            {days.map((d) => (d === 0 ? "в день" : `за ${d} дн.`)).join(", ") ||
              "выключены"}
          </p>
          <p>
            Ответственный:{" "}
            {choice.data?.find((c) => c.user === values.responsible)?.name ||
              snapshot?.responsible_name ||
              "Я"}
          </p>
          <p>
            {values.annual ? "Ежегодно" : "Однократно"} ·{" "}
            {values.location || "Без места"}
          </p>
          <p>
            Получатели:{" "}
            {values.all
              ? "Все назначенные руководители"
              : choice.data
                  ?.filter((c) => recipients.includes(c.id))
                  .map((c) => c.name)
                  .join(", ") || "Не выбраны"}
          </p>
          <Button variant="secondary" onClick={() => setPreview(false)}>
            Исправить
          </Button>
          <Button
            onClick={() => mutation.mutate()}
            busy={mutation.isPending}
            disabled={!datePreview.data}
          >
            Сохранить событие
          </Button>
        </Card>
      ) : (
        <form onSubmit={form.handleSubmit(() => setPreview(true))}>
          <Field label="Название" error={form.formState.errors.title?.message}>
            <input {...form.register("title")} maxLength={160} autoFocus />
          </Field>
          <Field label="Дата" error={form.formState.errors.starts_on?.message}>
            <input type="date" {...form.register("starts_on")} />
          </Field>
          <details>
            <summary>Дополнительно</summary>
            <Field label="Время">
              <input type="time" {...form.register("starts_at")} />
            </Field>
            <Field label="Место">
              <input {...form.register("location")} maxLength={160} />
            </Field>
            <Field label="Повтор">
              <select
                {...form.register("annual", {
                  setValueAs: (v) => v === "true" || v === true,
                })}
              >
                <option value="false">Разово</option>
                <option value="true">Ежегодно</option>
              </select>
            </Field>
            <Field label="Ответственный">
              <select {...form.register("responsible")}>
                <option value="">Я</option>
                {choice.data?.map((c) => (
                  <option key={c.id} value={c.user}>
                    {c.name}
                  </option>
                ))}
              </select>
            </Field>
          </details>
          <Field label="Аудитория">
            <select
              {...form.register("all", {
                setValueAs: (v) => v === "true" || v === true,
              })}
            >
              <option value="true">Все назначенные руководители</option>
              <option value="false">Выбрать руководителей</option>
            </select>
          </Field>
          {!values.all && (
            <div className="stack">
              {choice.data?.map((c) => (
                <label key={c.id}>
                  <input
                    type="checkbox"
                    checked={recipients.includes(c.id)}
                    onChange={(e) =>
                      setRecipients(
                        e.target.checked
                          ? [...recipients, c.id]
                          : recipients.filter((id) => id !== c.id),
                      )
                    }
                  />{" "}
                  {c.name}
                </label>
              ))}
            </div>
          )}
          <Intervals days={days} setDays={setDays} />
          {choice.error && <ErrorState error={choice.error} />}
          <Button type="submit" disabled={!values.all && !recipients.length}>
            Проверить событие
          </Button>
        </form>
      )}
      {mutation.error && (
        <>
          <ErrorState error={mutation.error} />
          {snapshot && (
            <Button variant="secondary" onClick={reload}>
              Перечитать актуальные данные
            </Button>
          )}
        </>
      )}
    </>
  );
}
export function Intervals({
  days,
  setDays,
}: {
  days: number[];
  setDays: (days: number[]) => void;
}) {
  return (
    <fieldset>
      <legend>Напоминания</legend>
      <div className="segment">
        {[7, 3, 1, 0].map((d) => (
          <button
            type="button"
            key={d}
            aria-pressed={days.includes(d)}
            onClick={() =>
              setDays(
                days.includes(d)
                  ? days.filter((n) => n !== d)
                  : [...days, d].sort((a, b) => b - a),
              )
            }
          >
            {d === 0 ? "В день" : `За ${d} дн.`}
          </button>
        ))}
      </div>
    </fieldset>
  );
}
