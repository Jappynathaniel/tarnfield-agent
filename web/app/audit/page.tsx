"use client";
import { useEffect, useState } from "react";
import { call, useData, when, words } from "@/lib/api";
import { Shell } from "@/components/shell";
import { Badge, Button, Card } from "@/components/ui";

export default function Audit() {
  const [id, setId] = useState<string | null>(null);
  useEffect(() => setId(new URLSearchParams(location.search).get("id")), []);
  const { data, error } = useData(id ? `/submissions/${id}/audit` : null);

  async function exportPdf() {
    const url = URL.createObjectURL(await (await call(`/submissions/${id}/audit.pdf`)).blob());
    Object.assign(document.createElement("a"), { href: url, download: "audit.pdf" }).click();
    URL.revokeObjectURL(url);
  }

  return (
    <Shell title="Audit record">{() => (
      <>
        {error && <p className="text-red-700">{error}</p>}
        {data && (
          <Card title={data.first_broken_event == null ? <Badge tone="accept">Hash chain verified</Badge> : <Badge tone="decline">Chain broken at event {data.first_broken_event}</Badge>} aside={<Button variant="outline" onClick={exportPdf}>Export PDF</Button>}>
            <ol className="space-y-3 text-sm">
              {data.events.map((e: any) => (
                <li key={e.id} className="border-l-2 border-zinc-200 pl-3">
                  <p><b>{words(e.event)}</b>{e.to_state && <span className="text-zinc-500"> · {words(e.from_state)} → {words(e.to_state)}</span>}</p>
                  <p className="text-xs text-zinc-500">{when(e.at)} · {e.actor_type}: {e.actor_id}</p>
                  <details><summary className="cursor-pointer text-xs">What was recorded</summary><pre className="mt-1 overflow-x-auto rounded bg-zinc-100 p-2 text-xs">{JSON.stringify({ ...e.payload, versions: e.versions, hash: e.hash }, null, 2)}</pre></details>
                </li>
              ))}
            </ol>
          </Card>
        )}
      </>
    )}</Shell>
  );
}
