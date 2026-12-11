import { createContext, useContext } from "react";
import type { Me } from "./api";
export interface AppState {
  me: Me;
  notify: (text: string) => void;
  dirty: boolean;
  dirtyRef: { current: boolean };
  setDirty: (value: boolean) => void;
  logout: () => void;
}
export const AppContext = createContext<AppState | null>(null);
export function useApp() {
  const value = useContext(AppContext);
  if (!value) throw new Error("App context unavailable");
  return value;
}
