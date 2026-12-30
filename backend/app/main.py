"""HTTP API. Roles are checked here and again in decide.py."""
from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import audit, auth, decide, ingest, mail, report, worker
from app.config import settings
from app.db import tx

SCHEMA = Path(__file__).parents[2] / "db" / "schema.sql"
WEB = Path(__file__).parents[2] / "web" / "out"


def init_db() -> None:
    with tx() as conn:
        conn.execute("select pg_advisory_xact_lock(814003)")
        if not conn.execute("select to_regclass('public.submissions') as t").fetchone()["t"]:
            conn.execute(SCHEMA.read_text())
        auth.seed_users(conn)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.run_worker:
        if settings.auth_secret == "dev-only-change-me" and settings.model_provider == "anthropic":
            raise RuntimeError("set AUTH_SECRET before running the live app")
        init_db()
        threading.Thread(target=worker.forever, daemon=True).start()
    yield


app = FastAPI(title="Tarnfield submissions", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","), allow_methods=["*"],
                   allow_headers=["*"])


@app.exception_handler(decide.Refused)
def refused(_: Request, e: decide.Refused):
    return JSONResponse({"detail": str(e)}, status_code=e.status)


@app.exception_handler(ValueError)
def bad_input(_: Request, e: ValueError):
    return JSONResponse({"detail": str(e)}, status_code=422)


def current_user(authorization: str = Header("")) -> dict:
    user = auth.user_for(authorization.removeprefix("Bearer "))
    if not user:
        raise HTTPException(401, "sign in")
    return user


def only(*roles: str):
    def check(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, f"only for: {', '.join(roles)}")
        return user

    return check


ASSISTANT = only("assistant")
AUDITORS = only("compliance", "cuo")


class Login(BaseModel):
    email: str
    password: str


class Decision(BaseModel):
    action: str
    reason: str


class Approval(BaseModel):
    body: str | None = None


class Note(BaseModel):
    note: str


def _files(uploads: list[UploadFile]) -> list[tuple[str, bytes]]:
    return [(u.filename or "file", u.file.read(ingest.MAX_BYTES + 1)) for u in uploads]


@app.get("/health")
def health() -> dict:
    return {"ok": True, "model": settings.model_id, "provider": settings.model_provider}


@app.post("/login")
def login(body: Login):
    session = auth.login(body.email, body.password)
    if not session:
        raise HTTPException(401, "wrong email or password")
    return session


@app.post("/mail", status_code=201)
def receive_mail(files: list[UploadFile], user: dict = Depends(ASSISTANT)):
    """The stand-in mailbox: each file is one email exactly as received."""
    return {"ids": [mail.receive(raw, user["email"]) for _, raw in _files(files)]}


@app.post("/submissions", status_code=201)
def submit(broker: str = Form(...), subject: str = Form(...), files: list[UploadFile] | None = File(None),
           user: dict = Depends(ASSISTANT)):
    with tx() as conn:
        sid = ingest.create_submission(conn, broker, subject, _files(files or []), user["email"])
    return {"id": sid}


@app.post("/submissions/{sid}/reply")
def reply(sid: UUID, files: list[UploadFile], user: dict = Depends(ASSISTANT)):
    decide.broker_reply(sid, user, _files(files))
    return {"ok": True}


@app.get("/api/queue")
def queue(_: dict = Depends(current_user)):
    with tx() as conn:
        return report.queue(conn)


@app.get("/submissions/{sid}")
def case(sid: UUID, user: dict = Depends(current_user)):
    with tx() as conn:
        found = report.case(conn, sid, user["role"])
    if not found:
        raise HTTPException(404, "no such submission")
    return found


@app.post("/submissions/{sid}/decision")
def decision(sid: UUID, body: Decision, user: dict = Depends(current_user)):
    decide.decide(sid, user, body.action, body.reason)
    return {"ok": True}


@app.post("/outbox/{oid}/approve")
def approve(oid: UUID, body: Approval, user: dict = Depends(current_user)):
    decide.approve(oid, user, body.body)
    return {"ok": True}


@app.post("/submissions/{sid}/resolve")
def resolve(sid: UUID, body: Note, user: dict = Depends(current_user)):
    decide.resolve(sid, user, body.note)
    return {"ok": True}


@app.get("/submissions/{sid}/audit")
def trail(sid: UUID, _: dict = Depends(AUDITORS)):
    with tx() as conn:
        return report.audit_trail(conn, sid)


@app.get("/submissions/{sid}/audit.pdf")
def trail_pdf(sid: UUID, _: dict = Depends(AUDITORS)):
    with tx() as conn:
        row = conn.execute("select ref from submissions where id=%s", (sid,)).fetchone()
        if not row:
            raise HTTPException(404, "no such submission")
        pdf = report.audit_pdf(row["ref"], report.audit_trail(conn, sid))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="audit-{row["ref"]}.pdf"'})


@app.get("/audit/verify")
def verify(_: dict = Depends(AUDITORS)):
    with tx() as conn:
        broken = audit.verify_chain(conn)
    return {"verified": broken is None, "first_broken_event": broken}


@app.get("/api/outbox")
def outbox(_: dict = Depends(current_user)):
    with tx() as conn:
        return report.outbox(conn)


@app.get("/metrics")
def metrics(_: dict = Depends(current_user)):
    with tx() as conn:
        return report.metrics(conn)

# The screens are static files built from web/. Mounted last so API routes win.
if WEB.is_dir():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
