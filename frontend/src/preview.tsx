import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { Button, Card, EmptyState, Field, ThemeRow } from "./components/ui";
import "./styles/app.css";
// Separate Vite development entry, never referenced by index.html or production build.
if (import.meta.env.DEV)
  createRoot(document.getElementById("root")!).render(
    <MemoryRouter>
      <div className="app">
        <h1>Синтетический preview</h1>
        <Card>
          <h2>Карточка</h2>
          <p>Компоненты без бизнес-данных и подключения к API.</p>
        </Card>
        <Field label="Имя">
          <input defaultValue="Анна" />
        </Field>
        <Button>Основное действие</Button>
        <EmptyState />
        <ThemeRow />
      </div>
    </MemoryRouter>,
  );
