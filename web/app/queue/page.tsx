"use client";
import Link from "next/link";
import { useState } from "react";
import { call, money, useData, when, words } from "@/lib/api";
import { Shell } from "@/components/shell";
import { Badge, Button, Card, field, Sheet, Table } from "@/components/ui";

export default function Queue() {
  return <Shell title="Submissions">{(user) => <Body role={user.role} />}</Shell>;
}

function Body({ role }: { role: string }) {
  const { data: rows, error, reload } = useData<any[]>("/api/queue");
  const { data: m } = useData("/metrics");
  const [state, setState] = useState("");
  const shown = (rows ?? []).filter((r) => !state || r.state === state);
  const states = [...new Set((rows ?? []).map((r) => r.state))];
  const stat = (label: string, value: React.ReactNode) => <Card><p className="text-xs text-zinc-500">{label}</p><p className="text-2xl font-semibold">{value}</p></Card>;

  return (
    <>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {stat("Answered by due time", m ? `${m.answered_on_time}/${m.due_or_answered}` : "—")}
        {stat("Awaiting decision", m?.awaiting_decision ?? "—")}
        {stat("Needs a person", m?.needs_review ?? "—")}
        {stat("Model cost per case", m ? `$${Number(m.avg_cost_usd).toFixed(3)}` : "—")}
      </div>
      {error && <p className="text-sm text-red-700">{error}</p>}
      <Card title="Queue, earliest due first" aside={
        <div className="flex gap-2">
          <select className={field} value={state} onChange={(e) => setState(e.target.value)} aria-label="Filter by state">
            <option value="">All states</option>{states.map((s) => <option key={s} value={s}>{words(s)}</option>)}
          </select>
          {role === "assistant" && <NewSubmission done={reload} />}
        </div>}>
        <Table head={["Reference", "Insured", "Broker", "Due", "State", "Appetite", "Insured value", "Assigned"]}>
          {shown.map((r) => (
            <tr key={r.id} className="hover:bg-zinc-50">
              <td><Link className="font-medium underline" href={`/case/?id=${r.id}`}>{r.ref}</Link></td>
              <td>{r.insured_name ?? r.subject}</td><td>{r.broker}</td>
              <td className={r.overdue ? "font-semibold text-red-700" : ""}>{when(r.due_at)}{r.overdue && " · late"}</td>
              <td>{words(r.state)}</td>
              <td>{r.appetite_band ? <Badge tone={r.appetite_band}>{r.appetite_band}</Badge> : "—"}</td>
              <td>{money(r.total_tiv)}</td><td>{r.assigned ?? words(r.required_tier)}</td>
            </tr>
          ))}
        </Table>
        {rows?.length === 0 && <p className="p-3 text-sm text-zinc-500">No submissions yet.</p>}
      </Card>
    </>
  );
}

function NewSubmission({ done }: { done: () => void }) {
  const [message, setMessage] = useState("");
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    try {
      await call("/submissions", { method: "POST", body: new FormData(form) });
      form.reset(); setMessage("Received. The agent is preparing it."); done();
    } catch (err) { setMessage((err as Error).message); }
  }
  return (
    <Sheet title="New submission" trigger={<Button>New submission</Button>}>
      <form onSubmit={submit} className="space-y-3 text-sm">
        <label className="block">Broker<input name="broker" required className={field} /></label>
        <label className="block">Email subject<input name="subject" required className={field} /></label>
        <label className="block">Email and attachments (.eml, .txt, .pdf, .xlsx)<input name="files" type="file" multiple className={field} /></label>
        <Button type="submit">Submit</Button>
        <p>{message}</p>
      </form>
    </Sheet>
  );
}
