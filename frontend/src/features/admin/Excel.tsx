import { invalidateDomain } from "../../lib/invalidation";
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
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
type S = components["schemas"];
const fieldNames: Record<string, string> = {
  id: "ID",
  version: "Ревизия",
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
  telegram_id: "Привязка Telegram",
};
export function Excel() {
  const { me, notify, setDirty } = useApp();
  const cache = useQueryClient();
  const [mode, setMode] = useState("create");
  const [file, setFile] = useState<File>();
  const [preview, setPreview] = useState<S["ImportOutput"]>();
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [confirm, setConfirm] = useState<"confirm" | "cancel">();
  const key = useRef(crypto.randomUUID());
  const [kind, setKind] = useState("employees");
  const [status, setStatus] = useState("all");
  const [department, setDepartment] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [compatible, setCompatible] = useState(true);
  const [month, setMonth] = useState(me.local_date.slice(0, 7));
  const [job, setJob] = useState<number>();
  const [downloadNote, setDownloadNote] = useState("");
  const review = useQuery({
    queryKey: ["import-review", preview?.review_id, page],
    queryFn: () =>
      api<S["ReviewOutput"]>(
        `/staff/excel/import/review/${preview!.review_id}?page=${page}`,
      ),
    enabled: !!preview?.review_id,
  });
  const delivery = useQuery({
    queryKey: ["file-job", job],
    queryFn: () => api<S["FileJob"]>(`/staff/file-deliveries/${job}`),
    enabled: !!job,
    refetchInterval: (q) =>
      q.state.data?.status === "pending" || q.state.data?.status === "sending"
        ? 2000
        : false,
  });
  useDirty(!!file || !!preview?.token);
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
        body.append("mode", mode);
        setPreview(
          await api<S["ImportOutput"]>("/staff/excel/import/preview", {
            method: "POST",
            body,
            key: key.current,
          }),
        );
        setFile(undefined);
        setPage(0);
        key.current = crypto.randomUUID();
      } else if (operation === "resume") {
        setPreview(
          await api<S["ImportOutput"]>("/staff/excel/import/resume", {
            method: "POST",
            key: crypto.randomUUID(),
          }),
        );
        setPage(0);
      } else {
        const response = await api<S["ImportResult"]>(
          "/staff/excel/import/" + operation,
          { method: "POST", body: { token: preview?.token }, key: key.current },
        );
        setPreview(undefined);
        setConfirm(undefined);
        setDirty(false);
        key.current = crypto.randomUUID();
        await invalidateDomain(cache, "employees");
        notify(
          operation === "cancel"
            ? "Импорт отменён"
            : response.count === null
              ? "Импорт уже выполнен"
              : `Обработано: ${response.count}`,
        );
      }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const parameters = {
    kind,
    status,
    department,
    start: start || undefined,
    end: end || undefined,
    compatible: kind === "employees" && compatible,
    ...(kind === "calendar" ? { month: month + "-01" } : {}),
  };
  const query = new URLSearchParams(
    Object.entries(parameters)
      .filter(([k, v]) => k !== "kind" && v !== undefined)
      .map(([k, v]) => [k, String(v)]),
  );
  const get = async (template = false) => {
    setBusy(true);
    setError(undefined);
    try {
      await download(
        template
          ? "/staff/excel/template?mode=" + mode
          : `/admin/excel/export/${kind}?${query}`,
      );
      setDownloadNote(
        "Запрос на скачивание передан браузеру. Сохранение файла браузер не подтверждает.",
      );
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const send = async (template = false) => {
    setBusy(true);
    setError(undefined);
    try {
      const result = await api<S["FileJob"]>("/staff/file-deliveries", {
        method: "POST",
        body: template ? { kind: "template", mode } : parameters,
        key: crypto.randomUUID(),
      });
      setJob(result.id);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeader title="Импорт и экспорт" back />
      <Card>
        <h2>Импорт сотрудников</h2>
        <p>
          До 2 МБ, 1000 строк, один лист. До подтверждения карточки не меняются.
        </p>
        <Field label="Режим импорта">
          <select
            value={mode}
            disabled={!!preview}
            onChange={(e) => {
              setMode(e.target.value);
              key.current = crypto.randomUUID();
            }}
          >
            <option value="create">Добавить новых</option>
            <option value="update">Обновить по ID</option>
          </select>
        </Field>
        <Button variant="secondary" busy={busy} onClick={() => get(true)}>
          Скачать шаблон
        </Button>
        <Button variant="secondary" disabled={busy} onClick={() => send(true)}>
          Отправить шаблон в мой личный чат
        </Button>
        <details>
          <summary>Колонки и пример</summary>
          <p>
            Имя, фамилия, день и месяц обязательны при добавлении. Пример: Анна,
            Примерова, день 15, месяц 6. Пример не включён в строки шаблона.
          </p>
          <p>
            Обновление требует ID и ревизию из совместимого экспорта. Пустая
            ячейка сохраняет значение. Для удаления необязательного значения
            перечисли названия колонок в «очистить», например
            «отдел,комментарий». Отсутствующие в файле карточки не удаляются.
          </p>
          <p>
            Дата приёма — ДД.ММ.ГГГГ. Привязки Telegram меняет только администратор. Роли не
            импортируются.
          </p>
        </details>
        {!preview ? (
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
                  key.current = crypto.randomUUID();
                }}
              />
            </Field>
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
        ) : (
          <>
            <h2>Предпросмотр импорта</h2>
            <p>
              Всего: {preview.count} · Готово: {preview.valid} · С ошибками:{" "}
              {preview.invalid}
            </p>
            {review.isPending ? (
              <Skeleton />
            ) : review.error ? (
              <ErrorState error={review.error} />
            ) : (
              review.data?.items.map((row) => (
                <details key={row.number}>
                  <summary>
                    Строка {row.number} ·{" "}
                    {row.errors.length ? "Есть ошибки" : "Готово"}
                    {row.employee_id ? ` · карточка ${row.employee_id}` : ""}
                  </summary>
                  {row.errors.map((e, i) => (
                    <p role="alert" key={i}>
                      {e}
                    </p>
                  ))}
                  {Object.entries(row.after || {}).map(([name, value]) => (
                    <p key={name}>
                      <strong>{fieldNames[name] || name}</strong>:{" "}
                      {row.before
                        ? `${String(row.before[name] ?? "пусто")} → `
                        : ""}
                      {String(value ?? "пусто")}
                    </p>
                  ))}
                </details>
              ))
            )}
            <Pager
              page={page}
              more={review.data?.has_more || false}
              setPage={setPage}
            />
            {preview.token ? (
              <>
                <p>Подтверждение действует 15 минут.</p>
                <Button busy={busy} onClick={() => setConfirm("confirm")}>
                  Подтвердить импорт
                </Button>
                <Button
                  variant="danger"
                  disabled={busy}
                  onClick={() => setConfirm("cancel")}
                >
                  Отменить импорт
                </Button>
              </>
            ) : (
              <Button
                variant="secondary"
                onClick={async () => {
                  if (preview.review_id)
                    await api(
                      `/staff/excel/import/review/${preview.review_id}`,
                      { method: "DELETE", key: crypto.randomUUID() },
                    );
                  setPreview(undefined);
                }}
              >
                Выбрать другой файл
              </Button>
            )}
          </>
        )}
      </Card>
      {me.role === "admin" && (
        <Card>
          <h2>Экспорт</h2>
          <Field label="Что экспортировать">
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              {[
                ["employees", "Сотрудники"],
                ["events", "События"],
                ["calendar", "Календарь"],
                ["wishes", "Пожелания"],
                ["audit", "Аудит"],
              ].map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
          {["employees", "wishes"].includes(kind) && (
            <>
              <Field label="Активность">
                <select
                  value={status}
                  onChange={(e) => setStatus(e.target.value)}
                >
                  <option value="all">Все</option>
                  <option value="active">Активные</option>
                  <option value="archived">Архив</option>
                </select>
              </Field>
              <Field label="Отдел">
                <input
                  value={department}
                  maxLength={200}
                  onChange={(e) => setDepartment(e.target.value)}
                />
              </Field>
            </>
          )}
          {kind === "employees" && (
            <label>
              <input
                type="checkbox"
                checked={compatible}
                onChange={(e) => setCompatible(e.target.checked)}
              />{" "}
              Совместимый с импортом формат (ID и ревизии)
            </label>
          )}
          {kind === "calendar" && (
            <Field label="Месяц">
              <input
                type="month"
                value={month}
                onChange={(e) => setMonth(e.target.value)}
              />
            </Field>
          )}
          <Field
            label={kind === "employees" ? "Приём на работу: с" : "Период: с"}
          >
            <input
              type="date"
              value={start}
              onChange={(e) => setStart(e.target.value)}
            />
          </Field>
          <Field label="По">
            <input
              type="date"
              value={end}
              onChange={(e) => setEnd(e.target.value)}
            />
          </Field>
          <Button busy={busy} onClick={() => get()}>
            Скачать файл
          </Button>
          <Button variant="secondary" disabled={busy} onClick={() => send()}>
            Отправить файл в мой личный чат
          </Button>
        </Card>
      )}
      {downloadNote && <p role="status">{downloadNote}</p>}
      {delivery.data && (
        <p role="status">
          {(
            {
              pending: "Ожидает отправки ботом",
              sending: "Передаётся в Telegram",
              sent: "Отправлено в личный чат",
              expired: "Задание истекло или доступ изменён",
              failed: "Не удалось сформировать файл. Проверь фильтры и повтори запрос.",
              uncertain:
                "Результат не определён. Проверь личный чат перед новой отправкой",
            } as Record<string, string>
          )[delivery.data.status] || "Отправка недоступна"}
        </p>
      )}
      {delivery.error && <ErrorState error={delivery.error} />}{" "}
      {error !== undefined && <ErrorState error={error} />}{" "}
      {confirm && (
        <ConfirmDialog
          title={
            confirm === "confirm" ? "Применить изменения?" : "Отменить импорт?"
          }
          busy={busy}
          onClose={() => setConfirm(undefined)}
          onConfirm={() => run(confirm)}
        >
          <p>{preview?.count} строк</p>
          {error !== undefined && <ErrorState error={error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
