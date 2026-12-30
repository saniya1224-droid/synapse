import { useCallback, useEffect, useState } from "react";
import { readView, type View, writeView } from "./location";

export type Change = Partial<View> | ((view: View) => Partial<View>);

/** The view, in step with the address and with the Back and Forward buttons. */
export function useView(): [View, (change: Change) => void] {
  const [view, setView] = useState(() => readView(window.location.search));

  useEffect(() => {
    const follow = () => setView(readView(window.location.search));
    window.addEventListener("popstate", follow);
    return () => window.removeEventListener("popstate", follow);
  }, []);

  const change = useCallback((next: Change) => {
    // The address is the source of truth, so two changes in one event both count.
    const before = readView(window.location.search);
    const updated = { ...before, ...(typeof next === "function" ? next(before) : next) };
    const address = writeView(updated);
    if (address !== (window.location.search || "/")) window.history.pushState(null, "", address);
    setView(updated);
  }, []);

  return [view, change];
}
