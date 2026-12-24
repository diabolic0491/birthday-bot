import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { components } from "../../lib/schema";
import { Button, Card, ConfirmDialog, EmptyState, ErrorState, Field, PageHeader, Skeleton } from "../../components/ui";

type Choice = components["schemas"]["BroadcastChoice"];
type Preview = components["schemas"]["BroadcastPreview"];
type Status = components["schemas"]["BroadcastStatus"];

const TEST_MESSAGE = "Это тестовое сообщение от BirthdAI. Бот работает.";

function statusLabel(status: string) {
  return ({ queued: "В очереди", finished: "Завершена", cancelled: "Отменена", expired: "Истекла" } as Record<string, string>)[status] || "Предпросмотр";
}

export function Broadcasts() {
  const cache = useQueryClient();
  const [text, setText] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [message, setMessage] = useState("");
  const recipients = useQuery({
    queryKey: ["broadcast-recipients"],
    queryFn: () => api<Choice[]>("/admin/broadcasts/recipients"),
  });
  const latest = useQuery({
    queryKey: ["broadcast-latest"],
    queryFn: () => api<Status | null>("/admin/broadcasts/latest"),
    refetchInterval: query => query.state.data?.status === "queued" ? 3000 : false,
  });
  const freshSelection = selected.filter(id => recipients.data?.some(r => r.id === id));
  const previewMutation = useMutation({
    mutationFn: () => api<Preview>("/admin/broadcasts/preview", {
      method: "POST", key: crypto.randomUUID(), body: { text: text.trim(), recipients: freshSelection },
    }),
    onSuccess: value => { setPreview(value); setMessage(""); },
    onError: error => { setMessage(error.message); void recipients.refetch(); },
  });
  const confirm = useMutation({
    mutationFn: (id: number) => api<Status>(`/admin/broadcasts/${id}/confirm`, {
      method: "POST", key: crypto.randomUUID(), body: { confirmed: true },
    }),
    onSuccess: value => {
      cache.setQueryData(["broadcast-latest"], value);
      setPreview(null); setConfirmOpen(false); setText(""); setSelected([]);
      setMessage("");
      void cache.invalidateQueries({ queryKey: ["broadcast-latest"] });
    },
    onError: error => {
      setConfirmOpen(false);
      setMessage(error.message);
      void latest.refetch();
      void recipients.refetch();
    },
  });
  const cancel = useMutation({
    mutationFn: (id: number) => api<Status>(`/admin/broadcasts/${id}/cancel`, {
      method: "POST", key: crypto.randomUUID(),
    }),
    onSuccess: () => { setPreview(null); setConfirmOpen(false); setMessage(""); void recipients.refetch(); },
    onError: error => setMessage(error.message),
  });
  const busy = previewMutation.isPending || confirm.isPending || cancel.isPending;
  return (
    <>
      <PageHeader title="Рассылка" back />
      <p>Личное сообщение только выбранным активным пользователям, которые уже запускали бота. Отправка начинается после подтверждения.</p>
      {latest.data && (
        <Card>
          <h2>Последняя рассылка</h2>
          <p>{statusLabel(latest.data.status)} · получателей: {latest.data.count}</p>
          <dl className="broadcast-stats">
            <div><dt>Отправлено</dt><dd>{latest.data.sent}</dd></div>
            <div><dt>В очереди</dt><dd>{latest.data.pending + latest.data.attempting}</dd></div>
            <div><dt>Ошибки</dt><dd>{latest.data.error}</dd></div>
            <div><dt>Неизвестный результат</dt><dd>{latest.data.uncertain}</dd></div>
            <div><dt>Пропущено</dt><dd>{latest.data.skipped}</dd></div>
          </dl>
          <p><small>Ошибочные и неопределённые отправки не повторяются автоматически.</small></p>
        </Card>
      )}
      {latest.error && <ErrorState error={latest.error} retry={() => latest.refetch()} />}
      {preview ? (
        <Card>
          <h2>Предпросмотр сообщения</h2>
          <p className="broadcast-message">{preview.text}</p>
          <h3>Получателей: {preview.count}</h3>
          <ul className="broadcast-names">
            {preview.recipients.map(r => <li key={r.id}>{r.name}</li>)}
          </ul>
          <p><small>Проверь текст и список. Если доступ изменится, понадобится новый предпросмотр.</small></p>
          <Button onClick={() => setConfirmOpen(true)} disabled={busy}>
            Отправить сообщение
          </Button>
          <Button variant="secondary" onClick={() => cancel.mutate(preview.id)} busy={cancel.isPending} disabled={confirm.isPending}>Отменить предпросмотр</Button>
        </Card>
      ) : (
        <>
          <Card>
            <h2>Сообщение</h2>
            <Button variant="secondary" onClick={() => setText(TEST_MESSAGE)} disabled={busy}>Тестовое сообщение</Button>
            <Field label="Текст сообщения">
              <textarea rows={5} maxLength={1000} value={text} onChange={event => setText(event.target.value)} disabled={busy} />
            </Field>
            <p><small>{text.length} / 1000 символов · обычный текст</small></p>
          </Card>
          <Card>
            <h2>Получатели</h2>
            {recipients.isPending ? <Skeleton /> : recipients.error ?
              <ErrorState error={recipients.error} retry={() => recipients.refetch()} /> :
              recipients.data.length ? (
              <>
                <div className="actions">
                  <Button variant="secondary" onClick={() => setSelected(recipients.data.map(r => r.id))} disabled={busy}>Все</Button>
                  <Button variant="secondary" onClick={() => setSelected([])} disabled={busy}>Снять все</Button>
                </div>
                <p aria-live="polite">Выбрано: {freshSelection.length} из {recipients.data.length}</p>
                {recipients.data.map(r => (
                  <label className="broadcast-choice" key={r.id}>
                    <input type="checkbox" checked={selected.includes(r.id)} disabled={busy}
                      onChange={event => setSelected(old => event.target.checked ? Array.from(new Set([...old, r.id])) : old.filter(id => id !== r.id))} />
                    <span>{r.name}</span>
                  </label>
                ))}
              </>
            ) : <EmptyState title="Нет доступных получателей" text="Пользователи должны сначала открыть личный чат бота." />}
          </Card>
          <Button onClick={() => previewMutation.mutate()} busy={previewMutation.isPending}
            disabled={busy || !text.trim() || !freshSelection.length}>Предпросмотр</Button>
        </>
      )}
      {message && <p className="error-text" role="alert">{message}</p>}
      {confirmOpen && preview && (
        <ConfirmDialog title="Подтвердить рассылку?" busy={confirm.isPending}
          onClose={() => setConfirmOpen(false)} onConfirm={() => confirm.mutate(preview.id)}>
          <p>Отправить этот текст только выбранным получателям ({preview.count})? Доставленное сообщение нельзя отозвать.</p>
        </ConfirmDialog>
      )}
    </>
  );
}
