import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { components } from "../../lib/schema";
import { Button, Card, EmptyState, ErrorState, PageHeader, Skeleton } from "../../components/ui";

type Birthday = components["schemas"]["DirectoryBirthday"];
type Directory = { items: Birthday[]; page: number; has_more: boolean };
const two = (n: number) => String(n).padStart(2, "0");

export function PublicBirthdays() {
  const [page, setPage] = useState(0);
  const query = useQuery({
    queryKey: ["birthday-directory", page],
    queryFn: () => api<Directory>(`/birthdays?page=${page}`),
  });
  return (
    <>
      <PageHeader title="Дни рождения" />
      <p className="eyebrow">Все дни рождения · по ближайшим датам</p>
      {query.isPending ? <Skeleton /> : query.error ? (
        <ErrorState error={query.error} retry={() => query.refetch()} />
      ) : query.data.items.length ? (
        <Card>
          {query.data.items.map((p, index) => (
            <div className="row" key={index}>
              <div className="avatar" aria-hidden="true">{p.first_name[0]}{p.last_name[0]}</div>
              <span>
                <strong>{p.first_name} {p.last_name}</strong>
                <small>{two(p.birth_day)}.{two(p.birth_month)}</small>
              </span>
            </div>
          ))}
        </Card>
      ) : <EmptyState title="Пока нет дней рождения" text="Список появится после заполнения карточек сотрудников." />}
      <div className="pagination">
        {page > 0 && <Button variant="secondary" onClick={() => setPage(page - 1)}>Назад</Button>}
        {query.data?.has_more && <Button variant="secondary" onClick={() => setPage(page + 1)}>Далее</Button>}
      </div>
    </>
  );
}
