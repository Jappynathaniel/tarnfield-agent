"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { session, type User, words } from "@/lib/api";
import { Button } from "./ui";

export function Shell({ title, children }: { title: React.ReactNode; children: (user: User) => React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  useEffect(() => { const s = session(); if (!s) location.href = "/"; else setUser(s.user); }, []);
  if (!user) return null;
  return (
    <div>
      <nav className="border-b border-zinc-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center gap-6 px-4 py-3 text-sm">
          <span className="font-semibold">Tarnfield</span>
          <Link href="/queue/">Queue</Link>
          <Link href="/outbox/">Outbox</Link>
          <span className="ml-auto text-zinc-500">{user.name} · {words(user.role)}</span>
          <Button variant="outline" onClick={() => { localStorage.removeItem("session"); location.href = "/"; }}>Sign out</Button>
        </div>
      </nav>
      <main className="mx-auto max-w-6xl space-y-4 px-4 py-6"><h1 className="text-xl font-semibold">{title}</h1>{children(user)}</main>
    </div>
  );
}
