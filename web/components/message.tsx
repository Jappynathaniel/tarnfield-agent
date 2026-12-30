"use client";
import { useState } from "react";
import { send, when, words } from "@/lib/api";
import { Badge, Button, field } from "./ui";

export function Message({ m, role, done }: { m: any; role: string; done: () => void }) {
  const [body, setBody] = useState<string>(m.body);
  const [error, setError] = useState("");
  const editable = !m.sent_at && role === "assistant";
  return (
    <div className="space-y-2 rounded-lg border border-zinc-200 p-3">
      <div className="flex items-center justify-between text-sm">
        <span className="font-medium">{words(m.type)}</span>
        {m.sent_at ? <Badge tone="accept">sent {when(m.sent_at)}</Badge> : <Badge tone="refer">not sent</Badge>}
      </div>
      {editable
        ? <textarea className={field} rows={10} value={body} onChange={(e) => setBody(e.target.value)} />
        : <pre className="whitespace-pre-wrap font-sans text-sm text-zinc-700">{m.body}</pre>}
      {editable && <Button onClick={() => send(`/outbox/${m.id}/approve`, { body }).then(done).catch((e) => setError(e.message))}>Approve and send</Button>}
      {!m.sent_at && !editable && <p className="text-xs text-zinc-500">An underwriting assistant approves this before it goes to the broker.</p>}
      {error && <p className="text-sm text-red-700">{error}</p>}
    </div>
  );
}
