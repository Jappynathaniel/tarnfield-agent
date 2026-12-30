"use client";
import Link from "next/link";
import { useData } from "@/lib/api";
import { Shell } from "@/components/shell";
import { Message } from "@/components/message";
import { Card } from "@/components/ui";

export default function Outbox() {
  return <Shell title="Broker messages">{(user) => <Body role={user.role} />}</Shell>;
}

function Body({ role }: { role: string }) {
  const { data, reload } = useData<any[]>("/api/outbox");
  if (data?.length === 0) return <p className="text-sm text-zinc-500">No drafts yet.</p>;
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {data?.map((m) => (
        <Card key={m.id} title={<Link className="underline" href={`/case/?id=${m.submission_id}`}>{m.ref} · {m.insured_name}</Link>} aside={<span className="text-xs text-zinc-500">{m.broker}</span>}>
          <Message m={m} role={role} done={reload} />
        </Card>
      ))}
    </div>
  );
}
