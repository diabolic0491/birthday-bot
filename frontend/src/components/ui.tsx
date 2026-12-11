import { goBack } from "../lib/navigation";
import {
  useEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import { ArrowLeft, ChevronRight, Gift, LoaderCircle, X } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { telegram, readTheme, applyTheme } from "../lib/telegram";
import { useApp } from "../lib/context";

export function Button({
  children,
  className = "",
  variant = "primary",
  busy = false,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger";
  busy?: boolean;
}) {
  return (
    <button
      {...props}
      className={`button ${variant} ${className}`}
      disabled={props.disabled || busy}
      aria-busy={busy}
    >
      {busy && <LoaderCircle className="spin" size={18} />} {children}
    </button>
  );
}
export function Card({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return <section className={`card ${className}`}>{children}</section>;
}
export function PageHeader({
  title,
  back = false,
  action,
}: {
  title: string;
  back?: boolean;
  action?: ReactNode;
}) {
  const navigate = useNavigate();
  return (
    <header className="page-header">
      {back && (
        <button
          className="icon-button"
          aria-label="Назад"
          onClick={() => goBack(navigate)}
        >
          <ArrowLeft />
        </button>
      )}
      <h1>{title}</h1>
      {action}
    </header>
  );
}
export function Field({
  label,
  error,
  children,
}: {
  label: string;
  error?: string;
  children: ReactNode;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {error && (
        <span className="error-text" role="alert">
          {error}
        </span>
      )}
    </label>
  );
}
export function Illustration({ cake = false }: { cake?: boolean }) {
  return (
    <svg
      className="illustration"
      viewBox="0 0 128 128"
      role="presentation"
      aria-hidden="true"
    >
      <ellipse cx="64" cy="108" rx="41" ry="6" fill="var(--accent-soft)" />
      {cake ? (
        <>
          <path
            d="M26 68h76v30H26zM33 53h62v15H33z"
            fill="var(--accent-soft)"
            stroke="var(--accent)"
            strokeWidth="2"
          />
          <path
            d="M47 53V36m17 17V30m17 23V36"
            stroke="var(--accent)"
            strokeWidth="3"
          />
          <path
            d="M44 28l3-6 3 6m11-6 3-6 3 6m11 6 3-6 3 6"
            fill="var(--accent)"
          />
        </>
      ) : (
        <>
          <path
            d="m28 50 36 15 36-15v43l-36 15-36-15z"
            fill="var(--accent-soft)"
            stroke="var(--accent)"
            strokeWidth="2"
          />
          <path
            d="m22 44 42-16 42 16-42 17z"
            fill="var(--surface)"
            stroke="var(--accent)"
            strokeWidth="2"
          />
          <path
            d="M64 61v47M44 37l40 16"
            stroke="var(--accent)"
            strokeWidth="6"
          />
          <path
            d="M63 29C28 35 38 3 57 16l7 13c37 0 20-30 6-12z"
            fill="var(--accent-soft)"
            stroke="var(--accent)"
            strokeWidth="2"
          />
        </>
      )}
    </svg>
  );
}
export function EmptyState({
  title = "Пока нет пожеланий",
  text = "Добавь то, что хочется получить",
  children,
}: {
  title?: string;
  text?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <Illustration />
      <h2>{title}</h2>
      <p>{text}</p>
      {children}
    </div>
  );
}
export function Skeleton() {
  return (
    <div className="skeletons" role="status" aria-label="Загрузка">
      <div />
      <div />
      <div />
    </div>
  );
}
export function ErrorState({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  return (
    <Card>
      <p role="alert">
        {error instanceof Error
          ? error.message
          : "Не удалось загрузить данные."}
      </p>
      {retry && (
        <Button variant="secondary" onClick={retry}>
          Повторить
        </Button>
      )}
    </Card>
  );
}
export function Row({
  title,
  detail,
  to,
  icon,
}: {
  title: string;
  detail?: string;
  to: string;
  icon?: ReactNode;
}) {
  return (
    <Link className="row" to={to}>
      {icon || <Gift size={22} />}
      <span>
        <strong>{title}</strong>
        {detail && <small>{detail}</small>}
      </span>
      <ChevronRight size={20} />
    </Link>
  );
}
export function ConfirmDialog({
  title,
  children,
  onConfirm,
  onClose,
  busy = false,
}: {
  title: string;
  children?: ReactNode;
  onConfirm: () => void;
  onClose: () => void;
  busy?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onClose();
      }}
      aria-labelledby="confirm-title"
    >
      <div className="dialog-heading">
        <h2 id="confirm-title">{title}</h2>
        <button
          className="icon-button"
          onClick={onClose}
          disabled={busy}
          aria-label="Закрыть"
        >
          <X />
        </button>
      </div>
      {children}
      <div className="actions">
        <Button variant="secondary" onClick={onClose} disabled={busy}>
          Отмена
        </Button>
        <Button variant="danger" onClick={onConfirm} busy={busy}>
          Подтвердить
        </Button>
      </div>
    </dialog>
  );
}
export function Toast({ message }: { message: string }) {
  return message ? (
    <div className="toast" role="status">
      {message}
    </div>
  ) : null;
}
export function ThemeRow() {
  const [theme, setTheme] = useState(readTheme());
  return (
    <Field label="Тема">
      <select
        value={theme}
        onChange={(event) => {
          setTheme(event.target.value as "auto" | "light" | "dark");
          applyTheme(event.target.value as "auto" | "light" | "dark");
        }}
      >
        <option value="auto">Как в Telegram</option>
        <option value="light">Светлая</option>
        <option value="dark">Тёмная</option>
      </select>
    </Field>
  );
}
export function useDirty(dirty: boolean) {
  const { setDirty } = useApp();
  useEffect(() => {
    setDirty(dirty);
    const tg = telegram();
    if (dirty) tg?.enableClosingConfirmation?.();
    else tg?.disableClosingConfirmation?.();
    const before = (event: BeforeUnloadEvent) => {
      if (dirty) event.preventDefault();
    };
    window.addEventListener("beforeunload", before);
    return () => {
      setDirty(false);
      tg?.disableClosingConfirmation?.();
      window.removeEventListener("beforeunload", before);
    };
  }, [dirty, setDirty]);
}
