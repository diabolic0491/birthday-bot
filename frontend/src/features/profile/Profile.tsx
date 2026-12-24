import { invalidateDomain } from "../../lib/invalidation";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, Link } from "react-router-dom";
import { api, type Profile, type Employee } from "../../lib/api";
import { useApp } from "../../lib/context";
import { successHaptic } from "../../lib/telegram";
import {
  Button,
  Card,
  ErrorState,
  Field,
  Illustration,
  PageHeader,
  Skeleton,
  ThemeRow,
  useDirty,
} from "../../components/ui";

const schema = z.object({
  first_name: z.string().trim().min(1, "Введи имя").max(100),
  last_name: z.string().trim().min(1, "Введи фамилию").max(100),
  birthday: z
    .string()
    .regex(/^\d{2}\.\d{2}(\.\d{4})?$/, "Например, 15.06. Год необязателен"),
  department: z.string(),
  position: z.string(),
  patronymic: z.string(),
  comment: z.string(),
  hired_on: z.string(),
});
type Values = z.infer<typeof schema>;
export function profilePayload(
  values: Pick<Values, "first_name" | "last_name" | "birthday">,
) {
  const [day, month, year] = values.birthday.split(".").map(Number);
  return {
    first_name: values.first_name,
    last_name: values.last_name,
    birth_day: day,
    birth_month: month,
    birth_year: year === undefined ? null : year,
  };
}
export function ProfilePage() {
  const { me } = useApp();
  const query = useQuery({
    queryKey: ["profile"],
    queryFn: () => api<Profile | null>("/me/profile"),
  });
  if (query.isPending) return <Skeleton />;
  if (query.error)
    return <ErrorState error={query.error} retry={() => query.refetch()} />;
  if (!query.data) return <ProfileEditor />;
  const p = query.data;
  return (
    <>
      <PageHeader title="Мой профиль" back={me.role !== "employee"} />
      <Card>
        <div className="avatar large">
          {p.first_name[0]}
          {p.last_name[0]}
        </div>
        <h2>
          {p.first_name} {p.last_name}
        </h2>
        <p>
          День рождения: {String(p.birth_day).padStart(2, "0")}.
          {String(p.birth_month).padStart(2, "0")}
          {p.birth_year ? `.${p.birth_year}` : ""}
        </p>
        <small>Ближайшее наступление — {p.display_date}</small>
      </Card>
      <Link className="button primary" to="/profile/edit">
        Редактировать профиль
      </Link>
      <Card>
        <ThemeRow />
        {me.bot_username && (
          <a
            className="text-link"
            href={`https://t.me/${encodeURIComponent(me.bot_username)}`}
            target="_blank"
            rel="noreferrer"
          >
            Открыть чат бота
          </a>
        )}
      </Card>
    </>
  );
}
export function ProfileEditor({
  person,
  employeeId,
  staff = false,
}: {
  person?: Employee;
  employeeId?: number;
  staff?: boolean;
}) {
  const query = useQuery({
    queryKey: ["profile"],
    queryFn: () => api<Profile | null>("/me/profile"),
    enabled: !staff && !employeeId,
  });
  if (!staff && !employeeId && query.isPending) return <Skeleton />;
  if (!staff && !employeeId && query.error)
    return <ErrorState error={query.error} />;
  return (
    <ProfileFields
      initial={staff || employeeId ? person : query.data}
      person={person}
      employeeId={employeeId}
      staff={staff}
    />
  );
}
function ProfileFields({
  initial,
  person,
  employeeId,
  staff,
}: {
  initial?: Profile | null;
  person?: Employee;
  employeeId?: number;
  staff?: boolean;
}) {
  const [current, setCurrent] = useState(initial);
  const { me, notify, setDirty } = useApp();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [preview, setPreview] = useState<Values | null>(null);
  const [datePreview, setDatePreview] = useState("");
  const previewRequest = useMutation({
    mutationFn: async (values: Values) => {
      const dates = await api<{ display_date: string }>("/me/profile/preview", {
        method: "POST",
        body: profilePayload(values),
      });
      setDatePreview(dates.display_date);
      setPreview(values);
    },
  });
  const request = useRef({ key: crypto.randomUUID(), fingerprint: "" });
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      first_name: current?.first_name || "",
      last_name: current?.last_name || "",
      birthday: current
        ? `${String(current.birth_day).padStart(2, "0")}.${String(current.birth_month).padStart(2, "0")}${current.birth_year ? "." + current.birth_year : ""}`
        : "",
      department: person?.department || "",
      position: person?.position || "",
      patronymic: person?.patronymic || "",
      comment: person?.comment || "",
      hired_on: person?.hired_on || "",
    },
  });
  useDirty(form.formState.isDirty);
  const mutation = useMutation({
    mutationFn: async (values: Values) => {
      const data: Record<string, unknown> = { ...profilePayload(values) };
      if (current) data.version = current.version;
      if (staff || employeeId || person) {
        for (const key of [
          "department",
          "position",
          "patronymic",
          "comment",
          "hired_on",
        ] as const)
          data[key] = values[key] || null;
      }
      const fingerprint = JSON.stringify(data);
      if (fingerprint !== request.current.fingerprint)
        request.current = { key: crypto.randomUUID(), fingerprint };
      return api<Profile>(
        staff || employeeId
          ? employeeId
            ? `/staff/employees/${employeeId}`
            : "/staff/employees"
          : "/me/profile",
        {
          method: current ? "PATCH" : "POST",
          body: data,
          key: request.current.key,
        },
      );
    },
    onSuccess: async (saved) => {
      setDirty(false);
      form.reset(form.getValues());
      await invalidateDomain(cache, "employees");
      successHaptic();
      notify("Профиль сохранён");
      navigate(
        staff || employeeId
          ? `/staff/employees/${saved.id}`
          : me.role === "employee"
            ? "/wishes"
            : "/profile",
        { replace: true },
      );
    },
  });

  return (
    <>
      <PageHeader
        title={
          staff || employeeId
            ? current
              ? "Редактировать сотрудника"
              : "Новый сотрудник"
            : current
              ? "Редактировать профиль"
              : "Давай познакомимся"
        }
        back={!!current || staff || !!employeeId}
      />
      {!current && !staff && !employeeId && <Illustration />}
      <form
        onSubmit={form.handleSubmit((values) => previewRequest.mutate(values))}
      >
        {preview ? (
          <Card>
            <h2>Проверь данные</h2>
            <p>
              {preview.first_name} {preview.last_name}
            </p>
            <p>{preview.birthday}</p>
            <small>Ближайшее наступление — {datePreview}</small>
            {(staff || employeeId) && (
              <p>
                {preview.department} {preview.position}
              </p>
            )}
            <Button
              type="button"
              variant="secondary"
              onClick={() => setPreview(null)}
            >
              Исправить
            </Button>
            <Button
              type="button"
              onClick={() => mutation.mutate(preview)}
              busy={mutation.isPending}
            >
              {staff || employeeId
                ? "Сохранить сотрудника"
                : "Сохранить профиль"}
            </Button>
          </Card>
        ) : (
          <>
            <Field
              label="Имя"
              error={form.formState.errors.first_name?.message}
            >
              <input
                autoComplete="given-name"
                maxLength={100}
                {...form.register("first_name")}
              />
            </Field>
            <Field
              label="Фамилия"
              error={form.formState.errors.last_name?.message}
            >
              <input
                autoComplete="family-name"
                maxLength={100}
                {...form.register("last_name")}
              />
            </Field>
            <Field
              label="День рождения"
              error={form.formState.errors.birthday?.message}
            >
              <input
                placeholder="15.06 или 15.06.1995"
                inputMode="decimal"
                {...form.register("birthday")}
              />
            </Field>
            <small>Год необязателен</small>
            {(staff || employeeId) && (
              <details>
                <summary>Дополнительно</summary>
                {(
                  [
                    "patronymic",
                    "department",
                    "position",
                    "hired_on",
                    "comment",
                  ] as const
                ).map((field, index) => (
                  <Field
                    key={field}
                    label={
                      [
                        "Отчество",
                        "Отдел",
                        "Должность",
                        "Дата приёма",
                        "Комментарий",
                      ][index]
                    }
                  >
                    <input
                      type={field === "hired_on" ? "date" : "text"}
                      {...form.register(field)}
                    />
                  </Field>
                ))}
              </details>
            )}
            <Button type="submit" busy={previewRequest.isPending}>
              {staff || employeeId ? "Проверить карточку" : "Проверить профиль"}
            </Button>
          </>
        )}
        {previewRequest.error && <ErrorState error={previewRequest.error} />}{" "}
        {mutation.error && <ErrorState error={mutation.error} />}{" "}
        {mutation.error && (
          <Button
            type="button"
            variant="secondary"
            onClick={async () => {
              const fresh = await api<Profile>(
                staff || employeeId
                  ? employeeId
                    ? `/staff/employees/${employeeId}`
                    : "/staff/employees"
                  : "/me/profile",
              );
              setCurrent(fresh);
              form.reset({
                department: (fresh as Employee).department || "",
                position: (fresh as Employee).position || "",
                patronymic: (fresh as Employee).patronymic || "",
                comment: (fresh as Employee).comment || "",
                hired_on: (fresh as Employee).hired_on || "",
                first_name: fresh.first_name,
                last_name: fresh.last_name,
                birthday: `${String(fresh.birth_day).padStart(2, "0")}.${String(fresh.birth_month).padStart(2, "0")}${fresh.birth_year ? "." + fresh.birth_year : ""}`,
              });
              setPreview(null);
              mutation.reset();
            }}
          >
            Перечитать актуальные данные
          </Button>
        )}
      </form>
    </>
  );
}
