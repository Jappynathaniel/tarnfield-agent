"use client";
import { useCallback, useEffect, useState } from "react";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "";

export type User = { email: string; name: string; role: string };
export const UNDERWRITERS = ["underwriter", "senior_underwriter", "cuo"];

export function session(): { token: string; user: User } | null {
  if (typeof window === "undefined") return null;
  try { return JSON.parse(localStorage.getItem("session") ?? "null"); } catch { return null; }
}

export async function call(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${session()?.token ?? ""}`);
  if (typeof init.body === "string") headers.set("Content-Type", "application/json");
  const res = await fetch(BASE + path, { ...init, headers });
  if (res.status === 401 && path !== "/login") { localStorage.removeItem("session"); location.href = "/"; }
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? res.statusText);
  return res;
}

export const send = (path: string, body: unknown) => call(path, { method: "POST", body: JSON.stringify(body) });

/** Load and keep fresh: agents work in the background, so screens poll. */
export function useData<T = any>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const reload = useCallback(() => {
    if (!path) return;
    call(path).then((r) => r.json()).then((d) => { setData(d); setError(""); }).catch((e) => setError(e.message));
  }, [path]);
  useEffect(() => { reload(); const t = setInterval(reload, 4000); return () => clearInterval(t); }, [reload]);
  return { data, error, reload };
}

export const money = (n: unknown) => n == null ? "—" : "$" + Number(n).toLocaleString("en-US");
export const when = (s?: string) => s ? new Date(s).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
export const words = (s?: string | null) => (s ?? "—").replaceAll("_", " ");
