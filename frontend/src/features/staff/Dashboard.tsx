import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { components } from "../../lib/schema";
import { Card, ErrorState, Skeleton } from "../../components/ui";
import { useApp } from "../../lib/context";

export function Dashboard() {
  const { me } = useApp();
  const query = useQuery({queryKey: ["dashboard"], queryFn: ({signal}) =>
    api<components["schemas"]["DashboardOutput"]>("/staff/dashboard", {signal})});
  if (query.isPending) return <Skeleton />;
  if (query.error) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const d = query.data;
  return <>
    <h2>Обзор</h2>
    <Card>
      <dl className="metrics" aria-label="Показатели команды">
        <div><dt>Дни рождения · 7 дней</dt><dd>{d.birthdays_7}</dd></div>
        <div><dt>Дни рождения · 30 дней</dt><dd>{d.birthdays_30}</dd></div>
        <div><dt>Активные сотрудники</dt><dd>{d.active}</dd></div>
        <div><dt>В архиве</dt><dd>{d.archived}</dd></div>
        <div><dt>Без пожеланий</dt><dd>{d.empty_wishes}</dd></div>
        {me.role === "admin" && <>
          <div><dt>Без доступа к боту</dt><dd>{d.unconnected}</dd></div>
          <div><dt>Ошибки уведомлений · 30 дней</dt><dd>{d.notification_errors}</dd></div>
        </>}
      </dl>
      <small>Периоды включают сегодня.{me.role === "admin" && " Ошибки: сбой, повтор или неопределённый результат; не подтверждение прочтения."}</small>
    </Card>
    <div className="quick-actions" aria-label="Быстрые действия">
      <Link className="button secondary" to="/staff/employees/new">Добавить сотрудника</Link>
      <Link className="button secondary" to="/staff/events/new">Добавить событие</Link>
      {me.role === "admin" && <>
        <Link className="text-link" to="/staff/invitations/new">Пригласить</Link>
        <Link className="text-link" to="/staff/journal?tab=notifications">Проверить уведомления</Link>
      </>}
    </div>
  </>;
}
