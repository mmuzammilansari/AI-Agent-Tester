"use client";
// The signed-in user's runs (GET /runs), refreshed every 3 s while any run is still going.
import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "./api";
import { FINISHED, type RunRecord } from "./types";

export function useRuns(enabled: boolean) {
  const [runs, setRuns] = useState<RunRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setRuns(await api<RunRecord[]>("/runs"));
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);
  useEffect(() => {
    if (enabled) load();
  }, [enabled, load]);
  const active = runs?.some((r) => !FINISHED.includes(r.status)) ?? false;
  useEffect(() => {
    if (!active) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [active, load]);
  return { runs, error, reload: load, active };
}
