import type { NavigateFunction } from "react-router-dom";
export function goBack(navigate: NavigateFunction) {
  if ((window.history.state?.idx || 0) > 0) navigate(-1);
  else navigate("/", { replace: true });
}
