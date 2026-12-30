"use client";
import { useState } from "react";
import { send } from "@/lib/api";
import { Button, Card, field } from "@/components/ui";

const ACCOUNTS = [["assistant@demo", "Underwriting assistant"], ["uw@demo", "Underwriter, up to $10M"], ["senior@demo", "Senior underwriter, up to $50M"], ["cuo@demo", "Chief Underwriting Officer"], ["compliance@demo", "Compliance"]];

export default function Login() {
  const [email, setEmail] = useState(ACCOUNTS[0][0]);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try {
      const data = await (await send("/login", { email, password })).json();
      localStorage.setItem("session", JSON.stringify(data));
      location.href = "/queue/";
    } catch (err) { setError((err as Error).message); }
  }

  return (
    <main className="mx-auto mt-24 max-w-sm px-4">
      <Card title="Tarnfield submissions">
        <form onSubmit={submit} className="space-y-3">
          <label className="block text-sm">Sign in as
            <select className={field} value={email} onChange={(e) => setEmail(e.target.value)}>{ACCOUNTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          </label>
          <label className="block text-sm">Demo password
            <input className={field} type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          {error && <p className="text-sm text-red-700">{error}</p>}
          <Button type="submit" className="w-full">Sign in</Button>
        </form>
      </Card>
    </main>
  );
}
