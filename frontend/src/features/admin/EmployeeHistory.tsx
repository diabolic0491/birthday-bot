import { useState } from "react";
import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { components } from "../../lib/schema";
import { Card, EmptyState, ErrorState, PageHeader, Skeleton } from "../../components/ui";
import { Pager } from "../staff/Staff";
import { Changes, auditLabel } from "./Journal";

export function EmployeeHistory() {
  const { id } = useParams();
  const [page, setPage] = useState(0);
  const query = useQuery({
    queryKey: ["employee-history", id, page],
    queryFn: ({ signal }) => api<{ items: components["schemas"]["AuditEntry"][]; has_more: boolean }>(
      `/admin/audit?entity=employee&entity_id=${encodeURIComponent(id || "")}&page=${page}`, { signal }),
  });
  return <>
    <PageHeader title="История изменений" back />
    <p>Карточка №{id}. Исторические неизвестные значения не восстанавливаются.</p>
    {query.isPending ? <Skeleton /> : query.error ? <ErrorState error={query.error} retry={() => query.refetch()} /> :
      query.data.items.length ? query.data.items.map(row => <Card key={row.id}><details>
        <summary>{auditLabel(row.action)} · {row.display_date}</summary><Changes row={row} />
      </details></Card>) : <EmptyState title="История пока пуста" text="Здесь появятся сохранённые изменения карточки" />}
    <Pager page={page} more={query.data?.has_more || false} setPage={setPage} />
  </>;
}
