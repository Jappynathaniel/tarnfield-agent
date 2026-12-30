"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { call, money, send, UNDERWRITERS, useData, when, words } from "@/lib/api";
import { Shell } from "@/components/shell";
import { Message } from "@/components/message";
import { Badge, Button, Card, field, Sheet, Table } from "@/components/ui";

const LIMIT: Record<string, string> = { underwriter: "$10M", senior_underwriter: "$50M", cuo: "no limit" };

export default function CasePage() {
  const [id, setId] = useState<string | null>(null);
  useEffect(() => setId(new URLSearchParams(location.search).get("id")), []);
  const { data, error, reload } = useData(id ? `/submissions/${id}` : null);
  return (
    <Shell title={data ? `${data.submission.ref} · ${data.submission.insured_name ?? data.submission.subject}` : "Submission"}>
      {(user) => error ? <p className="text-red-700">{error}</p> : data ? <Case c={data} role={user.role} reload={reload} /> : <p>Loading…</p>}
    </Shell>
  );
}

function Case({ c, role, reload }: { c: any; role: string; reload: () => void }) {
  const s = c.submission;
  const rec = c.recommendation;
  const appetite = c.rules.filter((r: any) => r.rule_set === "appetite" && r.rule_id !== "claims");
  const missing = c.rules.filter((r: any) => r.rule_set === "completeness").map((r: any) => r.rule_id);
  const claims = c.fields.filter((f: any) => /^(claims|history)/.test(f.field_path));
  const conflicts = c.fields.filter((f: any) => f.status === "conflict");
  const fact = (label: string, value: React.ReactNode) => <div><p className="text-xs text-zinc-500">{label}</p><p className="font-medium">{value}</p></div>;

  return (
    <>
      <Card>
        <div className="grid grid-cols-2 gap-4 text-sm md:grid-cols-5">
          {fact("Broker", s.broker)}
          {fact("Policy starts", s.policy_start_date ?? "—")}
          {fact("Insured value", money(s.total_tiv))}
          {fact("Appetite", s.appetite_band ? <Badge tone={s.appetite_band}>{s.appetite_band}</Badge> : "—")}
          {fact("State", <>{words(s.state)} · due {when(s.due_at)}</>)}
        </div>
      </Card>

      {s.state === "needs_review" && <Review id={s.id} reason={c.review_reason?.reason} done={reload} />}
      {c.flags.map((f: any) => (
        <p key={f.code} className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><b className="capitalize">{words(f.code)}.</b> {f.detail}</p>
      ))}
      {(missing.length > 0 || conflicts.length > 0) && (
        <Card title="Missing or disagreeing">
          <ul className="list-disc pl-5 text-sm">
            {missing.map((m: string) => <li key={m}>Missing: {words(m)}</li>)}
            {conflicts.map((f: any, i: number) => <li key={i}>{words(f.field_path)}: <b>{money(f.value)}</b> in {f.filename}</li>)}
          </ul>
        </Card>
      )}

      <div className="grid gap-4 md:grid-cols-3">
        <Card title="Appetite">
          <ul className="space-y-2 text-sm">
            {appetite.map((r: any, i: number) => (
              <li key={i} className="flex items-center justify-between gap-2">
                <span>{words(r.rule_id)}{r.detail.location ? `, location ${r.detail.location}` : ""}: {words(String(r.detail.name ?? r.detail.construction ?? r.detail.state ?? (r.detail.days != null ? `${r.detail.days} days` : "")))}</span>
                <Badge tone={r.band}>{r.band}</Badge>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Value and authority">
          <p className="text-2xl font-semibold">{money(s.total_tiv)}</p>
          <p className="mt-1 text-sm">Needs <b>{words(s.required_tier)}</b> ({LIMIT[s.required_tier] ?? "—"}).</p>
          {s.appetite_band === "refer" && <p className="mt-1 text-sm text-zinc-500">Outside standard appetite, so it goes to a senior or above.</p>}
        </Card>
        <Card title="Claims history">
          {!UNDERWRITERS.includes(role) && role !== "compliance" ? <p className="text-sm text-zinc-500">Visible to underwriters and compliance.</p> : claims.length === 0
            ? <p className="text-sm text-zinc-500">No claims on record.</p>
            : <ul className="space-y-1 text-sm">{claims.filter((f: any) => !/\.(year|valued_as_of)$/.test(f.field_path)).map((f: any, i: number) => <li key={i}>{f.source_quote}{f.origin === "policy_system" && <> <Badge tone="refer">our records</Badge></>}</li>)}</ul>}
        </Card>
      </div>

      {rec && (
        <Card title="Agent's recommendation" aside={<Badge tone={rec.action === "quote" ? "accept" : rec.action === "decline" ? "decline" : "refer"}>{words(rec.action)}</Badge>}>
          <p className="mb-3 text-sm">{rec.summary}</p>
          <ul className="space-y-2 text-sm">
            {rec.reasons.map((r: any, i: number) => (
              <li key={i} className="flex items-start justify-between gap-3">
                <span>{r.text}</span>
                <Sheet title="Evidence" trigger={<Button variant="outline">Source</Button>}>
                  {r.evidence.map((e: any, j: number) => (
                    <blockquote key={j} className="mb-3 border-l-2 border-zinc-300 pl-3 text-sm">
                      <p>“{e.quote ?? String(e.value)}”</p>
                      <p className="text-xs text-zinc-500">{words(e.field)} · {e.document ?? words(e.origin)}{e.page ? `, page ${e.page}` : ""} · {e.status}</p>
                    </blockquote>
                  ))}
                  {r.rules.map((x: any, j: number) => <p key={j} className="mb-2 text-sm">Rule {words(x.rule_id)}: {x.band ?? "missing"} <span className="text-zinc-500">{JSON.stringify(x.detail)}</span></p>)}
                </Sheet>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Decide c={c} role={role} done={reload} />

      {c.outbox.length > 0 && <Card title="Broker messages"><div className="space-y-3">{c.outbox.map((m: any) => <Message key={m.id} m={m} role={role} done={reload} />)}</div></Card>}
      {s.state === "waiting_on_broker" && role === "assistant" && <Reply id={s.id} done={reload} />}

      <Card title="Documents and extracted values" aside={(role === "compliance" || role === "cuo") && <Link className="text-sm underline" href={`/audit/?id=${s.id}`}>Audit record</Link>}>
        <p className="mb-3 text-sm text-zinc-500">{c.documents.map((d: any) => `${d.filename}${d.ocr_used ? " (scanned)" : ""}${d.readable ? "" : " (unreadable)"}`).join(" · ")}</p>
        <Sheet title="All values" trigger={<Button variant="outline">Show {c.fields.length} values</Button>}>
          <Table head={["Field", "Value", "Status", "From"]}>
            {c.fields.map((f: any, i: number) => <tr key={i}><td>{f.field_path}</td><td>{typeof f.value === "object" ? JSON.stringify(f.value) : String(f.value)}</td><td>{f.status}</td><td>{f.filename ?? words(f.origin)}</td></tr>)}
          </Table>
        </Sheet>
      </Card>
    </>
  );
}

function Decide({ c, role, done }: { c: any; role: string; done: () => void }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const s = c.submission;
  const past = c.decisions.length > 0 && (
    <ul className="space-y-1 text-sm">{c.decisions.map((d: any, i: number) => <li key={i}><b className="capitalize">{d.action}</b> by {d.name}, {when(d.decided_at)}: {d.reason}{d.overrode_recommendation && <> <Badge tone="refer">differs from recommendation</Badge></>}</li>)}</ul>
  );
  if (s.state !== "awaiting_decision") return past ? <Card title="Decision">{past}</Card> : null;
  const allowed = UNDERWRITERS.includes(role) && UNDERWRITERS.indexOf(role) >= UNDERWRITERS.indexOf(s.required_tier);
  const decide = (action: string) => send(`/submissions/${s.id}/decision`, { action, reason }).then(() => { setReason(""); setError(""); done(); }).catch((e) => setError(e.message));
  return (
    <Card title="Your decision">
      {past}
      {!allowed ? <p className="text-sm text-zinc-500">This case needs {words(s.required_tier)} authority.</p> : (
        <div className="space-y-3">
          <textarea className={field} rows={2} placeholder="Reason (required, goes on the record)" value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="flex gap-2">
            <Button disabled={!reason.trim()} onClick={() => decide("quote")}>Quote</Button>
            <Button disabled={!reason.trim()} variant="outline" onClick={() => decide("decline")}>Decline</Button>
            {role !== "cuo" && <Button disabled={!reason.trim()} variant="outline" onClick={() => decide("refer")}>Refer up</Button>}
          </div>
          {error && <p className="text-sm text-red-700">{error}</p>}
        </div>
      )}
    </Card>
  );
}

function Review({ id, reason, done }: { id: string; reason?: string; done: () => void }) {
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  return (
    <Card title="Needs a person">
      <p className="mb-2 text-sm">{reason}</p>
      <div className="flex gap-2">
        <input className={field} placeholder="What did you check?" value={note} onChange={(e) => setNote(e.target.value)} />
        <Button disabled={!note.trim()} onClick={() => send(`/submissions/${id}/resolve`, { note }).then(done).catch((e) => setError(e.message))}>Continue</Button>
      </div>
      {error && <p className="text-sm text-red-700">{error}</p>}
    </Card>
  );
}

function Reply({ id, done }: { id: string; done: () => void }) {
  const [error, setError] = useState("");
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    try { await call(`/submissions/${id}/reply`, { method: "POST", body: new FormData(e.currentTarget) }); done(); }
    catch (err) { setError((err as Error).message); }
  }
  return (
    <Card title="Broker replied">
      <form onSubmit={submit} className="flex gap-2"><input type="file" name="files" multiple required className={field} /><Button type="submit">Add files</Button></form>
      {error && <p className="text-sm text-red-700">{error}</p>}
    </Card>
  );
}
