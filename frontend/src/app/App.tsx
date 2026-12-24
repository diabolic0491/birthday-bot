import { goBack } from "../lib/navigation";
import { cleanLaunchHash } from "../lib/launch";
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  createHashRouter,
  Navigate,
  NavLink,
  Outlet,
  RouterProvider,
  useBlocker,
  useLocation,
  useNavigate,
} from "react-router-dom";
import {
  useQuery,
  useQueryClient,
  useIsFetching,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import {
  Gift,
  UserRound,
  UsersRound,
  CalendarDays,
  Settings,
  House,
} from "lucide-react";
import { api, setToken, type Me, type Profile, ApiError } from "../lib/api";
import { AppContext, useApp } from "../lib/context";
import { telegram, applyTheme, readTheme, syncViewport } from "../lib/telegram";
import {
  Card,
  ConfirmDialog,
  ErrorState,
  Skeleton,
  Toast,
} from "../components/ui";
const ProfileEditor = lazy(() => import("../features/profile/Profile").then(m => ({ default: m.ProfileEditor })));
const ProfilePage = lazy(() => import("../features/profile/Profile").then(m => ({ default: m.ProfilePage })));
const WishEditor = lazy(() => import("../features/wishes/Wishes").then(m => ({ default: m.WishEditor })));
const WishList = lazy(() => import("../features/wishes/Wishes").then(m => ({ default: m.WishList })));
const Broadcasts = lazy(() => import("../features/admin/Broadcasts").then(m => ({ default: m.Broadcasts })));
const EmployeeHistory = lazy(() => import("../features/admin/EmployeeHistory").then(m => ({ default: m.EmployeeHistory })));
const StaffHome = lazy(() =>
  import("../features/staff/Staff").then((m) => ({ default: m.StaffHome })),
);
const PublicBirthdays = lazy(() => import("../features/calendar/PublicBirthdays").then(m => ({ default: m.PublicBirthdays })));
const Employees = lazy(() =>
  import("../features/staff/Staff").then((m) => ({ default: m.Employees })),
);
const Birthdays = lazy(() =>
  import("../features/staff/Staff").then((m) => ({ default: m.Birthdays })),
);
const EmployeeCard = lazy(() =>
  import("../features/staff/Staff").then((m) => ({ default: m.EmployeeCard })),
);
const EmployeeEditor = lazy(() =>
  import("../features/staff/Staff").then((m) => ({
    default: m.EmployeeEditor,
  })),
);
const InviteEditor = lazy(() =>
  import("../features/staff/Staff").then((m) => ({ default: m.InviteEditor })),
);
const LinkEditor = lazy(() =>
  import("../features/staff/Staff").then((m) => ({ default: m.LinkEditor })),
);
const SettingsHome = lazy(() =>
  import("../features/staff/Staff").then((m) => ({ default: m.SettingsHome })),
);
const Calendar = lazy(() =>
  import("../features/calendar/Calendar").then((m) => ({
    default: m.Calendar,
  })),
);
const EventCard = lazy(() =>
  import("../features/calendar/Calendar").then((m) => ({
    default: m.EventCard,
  })),
);
const EventEditor = lazy(() =>
  import("../features/calendar/Calendar").then((m) => ({
    default: m.EventEditor,
  })),
);
const Notifications = lazy(() =>
  import("../features/settings/Settings").then((m) => ({
    default: m.Notifications,
  })),
);
const Recipients = lazy(() =>
  import("../features/settings/Settings").then((m) => ({
    default: m.Recipients,
  })),
);
const Schedule = lazy(() =>
  import("../features/settings/Settings").then((m) => ({
    default: m.Schedule,
  })),
);
const Workdays = lazy(() =>
  import("../features/settings/Settings").then((m) => ({
    default: m.Workdays,
  })),
);
const Access = lazy(() =>
  import("../features/settings/Settings").then((m) => ({ default: m.Access })),
);
const Excel = lazy(() =>
  import("../features/settings/Settings").then((m) => ({ default: m.Excel })),
);
const Journal = lazy(() =>
  import("../features/settings/Settings").then((m) => ({ default: m.Journal })),
);
const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 15000, refetchOnWindowFocus: "always" },
  },
});
function Home() {
  const { me } = useApp();
  const p = useQuery({
    queryKey: ["profile"],
    queryFn: () => api<Profile | null>("/me/profile"),
    enabled: me.role === "employee",
  });
  if (me.role !== "employee") return <Navigate to="/staff" replace />;
  if (p.isPending) return <Skeleton />;
  if (p.error) return <ErrorState error={p.error} />;
  return p.data ? <Navigate to="/wishes" replace /> : <ProfileEditor />;
}
function ScrollMemory() {
  const location = useLocation();
  const fetching = useIsFetching();
  const positions = useRef(new Map<string, number>());
  const pending = useRef<string | undefined>(undefined);
  const key = location.pathname + location.search;
  useLayoutEffect(() => {
    pending.current = key;
    const record = () => positions.current.set(key, window.scrollY);
    window.addEventListener("scroll", record, { passive: true });
    return () => window.removeEventListener("scroll", record);
  }, [key]);
  useLayoutEffect(() => {
    if (!fetching && pending.current === key) {
      pending.current = undefined;
      window.scrollTo(0, positions.current.get(key) || 0);
    }
  }, [fetching, key]);
  return null;
}
function Layout() {
  const { me, dirtyRef, setDirty } = useApp();
  const location = useLocation();
  const navigate = useNavigate();
  const blocker = useBlocker(() => dirtyRef.current);
  const staff = me.role !== "employee";
  const roots = staff
    ? ["/staff", "/staff/employees", "/staff/calendar", "/staff/settings"]
    : ["/wishes", "/profile", ...(me.capabilities.includes("birthdays") ? ["/birthdays"] : [])];
  const nested =
    !roots.includes(location.pathname) && location.pathname !== "/";
  useEffect(() => {
    const back = telegram()?.BackButton;
    const fn = () => goBack(navigate);
    if (nested) {
      back?.show();
      back?.onClick(fn);
    } else back?.hide();
    return () => back?.offClick(fn);
  }, [nested, navigate]);
  return (
    <div className="app">
      <ScrollMemory />
      <div className="brand">
        <span>
          birthdAI<span className="brand-dot">.</span>
        </span>
        <small>{me.display_name}</small>
      </div>
      <main>
        <Suspense fallback={<Skeleton />}>
          <Outlet />
        </Suspense>
      </main>
      {!nested && location.pathname !== "/" && (
        <nav className="bottom-nav" aria-label="Разделы">
          {(staff
            ? [
                { to: "/staff", label: "Главная", Icon: House },
                {
                  to: "/staff/employees",
                  label: "Сотрудники",
                  Icon: UsersRound,
                },
                {
                  to: "/staff/calendar",
                  label: "Календарь",
                  Icon: CalendarDays,
                },
                { to: "/staff/settings", label: "Настройки", Icon: Settings },
              ]
            : [
                { to: "/wishes", label: "Пожелания", Icon: Gift },
                ...(me.capabilities.includes("birthdays") ? [{ to: "/birthdays", label: "Дни рождения", Icon: CalendarDays }] : []),
                { to: "/profile", label: "Профиль", Icon: UserRound },
              ]
          ).map(({ to, label, Icon }) => (
            <NavLink key={to} to={to} end={to === "/staff"}>
              <Icon size={23} strokeWidth={1.8} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      )}
      {blocker.state === "blocked" && (
        <ConfirmDialog
          title="Отменить изменения?"
          onClose={() => blocker.reset()}
          onConfirm={() => {
            setDirty(false);
            blocker.proceed();
          }}
        >
          <p>Несохранённые данные будут потеряны.</p>
        </ConfirmDialog>
      )}
    </div>
  );
}
function RootGuard() {
  const { me } = useApp();
  const path = useLocation().pathname;
  if (/^\/staff\/broadcasts\/?$/i.test(path) && me.role !== "admin")
    return <Navigate to={me.role === "employee" ? "/" : "/staff/settings"} replace />;
  if (path === "/birthdays" && !me.capabilities.includes("birthdays"))
    return <Navigate to="/" replace />;
  if (me.role === "employee" && path.startsWith("/staff"))
    return <Navigate to="/" replace />;
  if (me.role !== "employee") {
    const adminOnly = [
      "/staff/access",
      "/staff/recipients",
      "/staff/schedule",
      "/staff/workdays",
      "/staff/journal",
      "/staff/broadcasts",
      "/staff/invitations/new",
    ];
    if (
      me.role !== "admin" &&
      (adminOnly.includes(path) || path.endsWith("/link") || path.endsWith("/history"))
    )
      return <Navigate to="/staff/settings" replace />;
    if (
      path === "/staff/notifications" &&
      !me.capabilities.includes("notifications")
    )
      return <Navigate to="/staff/settings" replace />;
    if (
      (path.startsWith("/profile") || path.startsWith("/wishes")) &&
      !me.capabilities.includes("profile")
    )
      return <Navigate to="/staff/settings" replace />;
  }
  return <Layout />;
}
const initialHash = cleanLaunchHash(window.location.hash);
if (initialHash !== window.location.hash)
  window.history.replaceState(
    null,
    "",
    window.location.pathname + window.location.search + initialHash,
  );
const router = createHashRouter([
  {
    element: <RootGuard />,
    children: [
      { path: "/", element: <Home /> },
      { path: "/wishes", element: <WishList /> },
      { path: "/wishes/new", element: <WishEditor /> },
      { path: "/wishes/:id/edit", element: <WishEditor /> },
      { path: "/profile", element: <ProfilePage /> },
      { path: "/birthdays", element: <PublicBirthdays /> },
      { path: "/profile/edit", element: <ProfileEditor /> },
      { path: "/staff", element: <StaffHome /> },
      { path: "/staff/birthdays", element: <Birthdays /> },
      { path: "/staff/summary", element: <Birthdays key="summary" /> },
      { path: "/staff/employees", element: <Employees /> },
      { path: "/staff/employees/new", element: <EmployeeEditor /> },
      { path: "/staff/employees/:id", element: <EmployeeCard /> },
      { path: "/staff/employees/:id/edit", element: <EmployeeEditor /> },
      { path: "/staff/employees/:id/link", element: <LinkEditor /> },
      { path: "/staff/employees/:id/history", element: <EmployeeHistory /> },
      { path: "/staff/invitations/new", element: <InviteEditor /> },
      { path: "/staff/events/new", element: <EventEditor /> },
      { path: "/staff/events/:id", element: <EventCard /> },
      { path: "/staff/events/:id/edit", element: <EventEditor /> },
      { path: "/staff/settings", element: <SettingsHome /> },
      { path: "/staff/calendar", element: <Calendar /> },
      { path: "/staff/notifications", element: <Notifications /> },
      { path: "/staff/recipients", element: <Recipients /> },
      { path: "/staff/schedule", element: <Schedule /> },
      { path: "/staff/workdays", element: <Workdays /> },
      { path: "/staff/access", element: <Access /> },
      { path: "/staff/excel", element: <Excel /> },
      { path: "/staff/journal", element: <Journal /> },
      { path: "/staff/broadcasts", element: <Broadcasts /> },
      { path: "/staff/employees/:owner/wishes/new", element: <WishEditor /> },
      {
        path: "/staff/employees/:owner/wishes/:id/edit",
        element: <WishEditor />,
      },
      { path: "*", element: <Navigate to="/" replace /> },
    ],
  },
]);
function Authenticated({
  initial,
  expire,
}: {
  initial: Me;
  expire: () => void;
}) {
  const [dirty, updateDirty] = useState(false);
  const dirtyRef = useRef(false);
  const setDirty = useCallback((value: boolean) => {
    dirtyRef.current = value;
    updateDirty(value);
  }, []);
  const [message, setMessage] = useState("");
  const [me, setMe] = useState(initial);
  const cache = useQueryClient();
  useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      const fresh = await api<Me>("/me");
      if (fresh.role !== me.role || fresh.employee_id !== me.employee_id) {
        cache.clear();
        setDirty(false);
      }
      if (JSON.stringify(fresh) !== JSON.stringify(me)) setMe(fresh);
      return fresh;
    },
    initialData: initial,
  });
  useEffect(() => {
    if (!message) return;
    const timeout = setTimeout(() => setMessage(""), 3000);
    return () => clearTimeout(timeout);
  }, [message]);
  const value = useMemo(
    () => ({
      me,
      dirty,
      dirtyRef,
      setDirty,
      notify: setMessage,
      logout: async () => {
        try {
          await api("/auth/logout", { method: "POST" });
        } finally {
          expire();
        }
      },
    }),
    [me, dirty, expire, setDirty],
  );
  return (
    <AppContext.Provider value={value}>
      <RouterProvider router={router} />
      <Toast message={message} />
    </AppContext.Provider>
  );
}
function Auth() {
  const [state, setState] = useState<
    "loading" | "outside" | "expired" | "denied" | "ready" | "error"
  >(() => (telegram()?.initData ? "loading" : "outside"));
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<unknown>();
  const [attempt, setAttempt] = useState(0);
  const config = useQuery({
    queryKey: ["public-config"],
    queryFn: () => api<{ bot_username: string }>("/config"),
    enabled: state === "outside",
  });
  const cache = useQueryClient();
  useEffect(() => {
    applyTheme(readTheme());
    syncViewport();
    const tg = telegram();
    const update = () => {
      applyTheme(readTheme());
      syncViewport();
    };
    const events = [
      "themeChanged",
      "viewportChanged",
      "safeAreaChanged",
      "contentSafeAreaChanged",
    ];
    events.forEach((e) => tg?.onEvent?.(e, update));
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    media.addEventListener("change", update);
    tg?.ready();
    tg?.expand?.();
    const denied = async (event: Event) => {
      cache.clear();
      setMe(null);
      setState("loading");
      if ((event as CustomEvent).detail === 401) {
        setToken();
        setState("expired");
        return;
      }
      try {
        setMe(await api<Me>("/me"));
        setState("ready");
        router.navigate("/", { replace: true });
      } catch {
        setToken();
        setState("expired");
      }
    };
    window.addEventListener("api-denied", denied);
    return () => {
      media.removeEventListener("change", update);
      events.forEach((e) => tg?.offEvent?.(e, update));
      window.removeEventListener("api-denied", denied);
    };
  }, [cache]);
  useEffect(() => {
    let active = true;
    const raw = telegram()?.initData;
    if (!raw) return;
    const boot = async () => {
      try {
        const session = await api<{ access_token: string; expires_at: string }>(
          "/auth/telegram",
          { method: "POST", body: { init_data: raw } },
        );
        if (!active) return;
        setToken(session.access_token, session.expires_at);
        const user = await api<Me>("/me");
        if (active) {
          setMe(user);
          setState("ready");
        }
      } catch (err) {
        if (active) {
          setError(err);
          setState(
            err instanceof ApiError && err.status === 403
              ? "denied"
              : err instanceof ApiError && err.status === 401
                ? "expired"
                : "error",
          );
        }
      }
    };
    void boot();
    return () => {
      active = false;
    };
  }, [attempt]);
  const expire = () => {
    setToken();
    cache.clear();
    setMe(null);
    setState("expired");
  };
  if (state === "ready" && me)
    return <Authenticated initial={me} expire={expire} />;
  return (
    <div className="app public">
      <div className="brand">
        birthdAI<span className="brand-dot">.</span>
      </div>
      {state === "loading" ? (
        <Skeleton />
      ) : state === "outside" ? (
        <Card>
          <h1>BirthdAI в Telegram</h1>
          <p>Открой приложение из личного чата своего бота.</p>
          {config.data?.bot_username && (
            <a
              className="button primary"
              href={`https://t.me/${config.data.bot_username}`}
            >
              Открыть в Telegram
            </a>
          )}
        </Card>
      ) : state === "denied" ? (
        <Card>
          <h1>Нужно приглашение</h1>
          <p>Попроси руководителя прислать приглашение</p>
        </Card>
      ) : state === "expired" ? (
        <Card>
          <h1>Сессия завершена</h1>
          <p>Открой приложение заново</p>
        </Card>
      ) : (
        <ErrorState
          error={error}
          retry={() => {
            setState("loading");
            setAttempt(attempt + 1);
          }}
        />
      )}
    </div>
  );
}
export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Auth />
    </QueryClientProvider>
  );
}
