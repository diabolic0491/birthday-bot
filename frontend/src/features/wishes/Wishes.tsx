import { invalidateDomain } from "../../lib/invalidation";
import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Gift, MoreHorizontal, Plus, ExternalLink } from "lucide-react";
import { api, type Profile, type Wish } from "../../lib/api";
import { useApp } from "../../lib/context";
import { openLink, successHaptic } from "../../lib/telegram";
import {
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Field,
  PageHeader,
  Skeleton,
  useDirty,
} from "../../components/ui";
export type WishPage = { items: Wish[]; page: number; has_more: boolean };
export function WishList({
  owner,
  embedded = false,
}: {
  owner?: number;
  embedded?: boolean;
}) {
  const [page, setPage] = useState(0);
  const { me } = useApp();
  const base = owner ? `/staff/employees/${owner}/wishes` : "/me/wishes";
  const query = useQuery({
    queryKey: ["wishes", owner || "own", page],
    queryFn: () => api<WishPage>(`${base}?page=${page}`),
  });
  const profile = useQuery({
    queryKey: ["profile"],
    queryFn: () => api<Profile | null>("/me/profile"),
    enabled: !embedded,
  });
  if (query.isPending) return <Skeleton />;
  if (query.error)
    return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const prefix = owner ? `/staff/employees/${owner}/wishes` : "/wishes";
  return (
    <>
      {!embedded && (
        <>
          <p className="eyebrow">
            Привет{profile.data ? `, ${profile.data.first_name}` : ""}!
          </p>
          <PageHeader title="Мои пожелания" back={me.role !== "employee"} />
          <p className="muted">Что тебе подарить на день рождения?</p>
        </>
      )}
      {query.data.items.length === 0 ? (
        <EmptyState />
      ) : (
        <div className="stack">
          {query.data.items.map((wish) => (
            <Card key={wish.id}>
              <div className="wish-heading">
                <Gift size={22} />
                <h2 className="wish-title">{wish.title}</h2>
                <Link
                  className="icon-button"
                  aria-label={`Изменить: ${wish.title}`}
                  to={`${prefix}/${wish.id}/edit`}
                >
                  <MoreHorizontal />
                </Link>
              </div>
              {wish.estimated_cost !== null && (
                <p className="price">
                  {wish.estimated_cost} {wish.currency}
                </p>
              )}
              {wish.url && (
                <button
                  className="text-link"
                  onClick={() => openLink(wish.url!)}
                >
                  Ссылка <ExternalLink size={14} />
                </button>
              )}
            </Card>
          ))}
        </div>
      )}
      <Link className="button primary" to={`${prefix}/new`}>
        <Plus size={20} />
        Добавить пожелание
      </Link>
      <div className="pagination">
        {page > 0 && (
          <Button variant="secondary" onClick={() => setPage(page - 1)}>
            Назад
          </Button>
        )}
        {query.data.has_more && (
          <Button variant="secondary" onClick={() => setPage(page + 1)}>
            Далее
          </Button>
        )}
      </div>
      {!embedded && me.role === "employee" && (
        <small>Только руководство видит твои пожелания.</small>
      )}
    </>
  );
}
const wishSchema = z.object({
  title: z
    .string()
    .trim()
    .min(1, "Напиши пожелание")
    .max(200, "До 200 символов"),
  url: z.string(),
  estimated_cost: z.string().regex(/^(\d+([.,]\d{1,2})?)?$/, "Например, 25.50"),
  currency: z.string().regex(/^[A-Z]{3}$/),
});
type Values = z.infer<typeof wishSchema>;
export function WishEditor() {
  const { owner: rawOwner, id } = useParams();
  const owner = rawOwner ? Number(rawOwner) : undefined;
  const base = owner ? `/staff/employees/${owner}/wishes` : "/me/wishes";
  const query = useQuery({
    queryKey: ["edit-wish", base, id],
    queryFn: () => api<Wish>(`${base}/${id}`),
    enabled: !!id,
  });
  if (id && query.isPending) return <Skeleton />;
  if (id && query.error) return <ErrorState error={query.error} />;
  return <WishFields initial={query.data} owner={owner} base={base} />;
}
function WishFields({
  initial,
  owner,
  base,
}: {
  initial?: Wish;
  owner?: number;
  base: string;
}) {
  const [item, setItem] = useState(initial);
  const { notify, setDirty } = useApp();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const [confirm, setConfirm] = useState(false);
  const deleteKey = useRef(crypto.randomUUID());
  const request = useRef({ key: crypto.randomUUID(), fingerprint: "" });
  const form = useForm<Values>({
    resolver: zodResolver(wishSchema),
    defaultValues: {
      title: item?.title || "",
      url: item?.url || "",
      estimated_cost: item?.estimated_cost || "",
      currency: item?.currency || "BYN",
    },
  });
  useDirty(form.formState.isDirty);
  const title = useWatch({ control: form.control, name: "title" }) || "";
  const done = async (message: string) => {
    setDirty(false);
    form.reset(form.getValues());
    await invalidateDomain(cache, "wishes");
    successHaptic();
    notify(message);
    navigate(owner ? `/staff/employees/${owner}` : "/wishes", {
      replace: true,
    });
  };
  const save = useMutation({
    mutationFn: (values: Values) => {
      const body = {
        ...values,
        url: values.url || null,
        estimated_cost: values.estimated_cost.replace(",", ".") || null,
        ...(item ? { revision: item.revision } : {}),
      };
      const fingerprint = JSON.stringify(body);
      if (request.current.fingerprint !== fingerprint)
        request.current = { key: crypto.randomUUID(), fingerprint };
      return api<Wish>(base + (item ? `/${item.id}` : ""), {
        method: item ? "PATCH" : "POST",
        body,
        key: request.current.key,
      });
    },
    onSuccess: () => done(item ? "Пожелание сохранено" : "Пожелание добавлено"),
  });
  const remove = useMutation({
    mutationFn: () =>
      api(
        `${base}/${item!.id}?revision=${encodeURIComponent(item!.revision)}`,
        { method: "DELETE", key: deleteKey.current },
      ),
    onSuccess: () => done("Пожелание удалено"),
  });

  return (
    <>
      <PageHeader
        title={item ? "Редактировать пожелание" : "Новое пожелание"}
        back
      />
      <form onSubmit={form.handleSubmit((values) => save.mutate(values))}>
        <Field
          label="Что ты хочешь получить?"
          error={form.formState.errors.title?.message}
        >
          <textarea
            autoFocus
            maxLength={200}
            rows={5}
            placeholder="Наушники или сертификат в книжный"
            {...form.register("title")}
          />
          <small>{title.length} / 200</small>
        </Field>
        <details
          open={!!item?.url || (item?.estimated_cost !== null && !!item)}
        >
          <summary>Добавить ссылку или цену</summary>
          <Field label="Ссылка">
            <input
              type="url"
              placeholder="https://"
              {...form.register("url")}
            />
          </Field>
          <Field
            label="Примерная цена"
            error={form.formState.errors.estimated_cost?.message}
          >
            <input inputMode="decimal" {...form.register("estimated_cost")} />
          </Field>
          <Field label="Валюта">
            <select {...form.register("currency")}>
              {["BYN", "RUB", "USD", "EUR"].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </Field>
        </details>
        {save.error && <ErrorState error={save.error} />}{" "}
        {(save.error || remove.error) && item && (
          <Button
            variant="secondary"
            type="button"
            onClick={async () => {
              const fresh = await api<Wish>(`${base}/${item.id}`);
              setItem(fresh);
              form.reset({
                title: fresh.title,
                url: fresh.url || "",
                estimated_cost: fresh.estimated_cost || "",
                currency: fresh.currency,
              });
              deleteKey.current = crypto.randomUUID();
              setConfirm(false);
              save.reset();
              remove.reset();
            }}
          >
            Перечитать актуальные данные
          </Button>
        )}
        <Button type="submit" busy={save.isPending}>
          Сохранить
        </Button>
        {item && (
          <Button
            type="button"
            variant="danger"
            onClick={() => setConfirm(true)}
          >
            Удалить пожелание
          </Button>
        )}
      </form>
      {confirm && (
        <ConfirmDialog
          title="Удалить пожелание?"
          onClose={() => setConfirm(false)}
          onConfirm={() => remove.mutate()}
          busy={remove.isPending}
        >
          {remove.error && <ErrorState error={remove.error} />}
        </ConfirmDialog>
      )}
    </>
  );
}
