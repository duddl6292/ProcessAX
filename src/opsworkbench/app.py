"""Demo-only web API. All inventory and policy records are fictional."""
from contextlib import asynccontextmanager, ExitStack
from dataclasses import asdict
from datetime import date
import hashlib
import hmac
import os
import re
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time
from typing import Annotated, Literal
from uuid import UUID

from dotenv import dotenv_values
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .demo_data import seed_decision_demo, seed_weekly_demo
from .domain import ACTORS, Actor, DomainError, ITEMS, SITES
from .evaluate import evaluate
from .model import Model
from .publication import DocumentInput, build_document
from .receipts import parse_receipts
from .retrieval import documents, retrieve
from .store import Store, json_value
from .weekly_draft import Topic, weekly_draft
from .weekly_report import report_week, weekly_report
from .weekly_webhook import send_weekly_webhook
from .workflow import Workflows
from .workflow_verification import run_workflow_verification

ASSETS = Path(__file__).with_name("web")
COOKIE = "ops_workbench_demo"
TRUSTED = ("localhost","127.0.0.1","[::1]","testserver")


class DemoLogin(BaseModel):
    persona: Literal["requester", "reviewer"]


class DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    key: UUID
    question: str = Field(default="",max_length=400)
    site: Literal["seoul","daejeon"] | None = None
    sku: Literal["MON-24","LAP-14","KEY-01","DOC-01"] | None = None
    quantity: int | None = Field(default=None,ge=1,le=100)

    @model_validator(mode="after")
    def require_input(self):
        if not self.question and not all((self.site,self.sku,self.quantity)):
            raise ValueError("질문 또는 사업장·장비·수량을 입력해 주세요.")
        return self


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    approve: bool = Field(strict=True)
    note: str = Field(default="",max_length=240)


class ReceiptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csv_text: str = Field(min_length=1,max_length=10_000)


ReviewText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]


class WeeklyFinalization(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    week: date
    draft_id: UUID
    edits: dict[Topic, ReviewText] = Field(default_factory=dict)
    note: str = Field(default="", max_length=800)


def create_app(root=None, dsn=None, enable_gemini=None, *, weekly_demo=False, decision_demo=False):
    local = dotenv_values(Path.cwd() / ".env", encoding="utf-8-sig", interpolate=False)
    settings = {**local, **os.environ}
    root = Path(root or settings.get("OPS_DATA_DIR") or ".workbench")
    dsn = dsn or settings.get("OPS_DATABASE_URL")
    use_gemini = enable_gemini if enable_gemini is not None else settings.get("OPS_ENABLE_GEMINI") == "1"
    key = (settings.get("GOOGLE_API_KEY") or "").strip() if use_gemini else None
    if use_gemini and not key:
        raise RuntimeError("OPS_ENABLE_GEMINI=1 requires GOOGLE_API_KEY.")
    model_name = settings.get("OPS_GEMINI_MODEL") or "gemini-3.6-flash"
    webhook_url = (settings.get("OPS_WEEKLY_WEBHOOK_URL") or "").strip()
    webhook_token = (settings.get("OPS_WEEKLY_WEBHOOK_TOKEN") or "").strip()
    secret = (settings.get("OPS_DEMO_SESSION_SECRET") or secrets.token_urlsafe(32)).encode()

    @asynccontextmanager
    async def lifespan(app):
        with ExitStack() as resources:
            if weekly_demo or decision_demo:
                prefix = "processax-decision-" if decision_demo else "processax-weekly-"
                directory = resources.enter_context(TemporaryDirectory(prefix=prefix))
                store = Store(Path(directory))
                seed = seed_decision_demo if decision_demo else seed_weekly_demo
                seed(store)
            else:
                store = Store(root,dsn)
            workflows = Workflows(store,Model(key,model_name))
            resources.callback(workflows.close)
            app.state.store = store
            app.state.workflows = workflows
            app.state.evaluation = evaluate(store)
            yield

    app = FastAPI(title="내부 운영 요청 워크벤치",version=__version__,lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=list(TRUSTED))

    def sign(value):
        return hmac.new(secret,value.encode(),hashlib.sha256).hexdigest()

    def actor_from_cookie(ops_workbench_demo: str | None = Cookie(default=None)) -> Actor:
        role,sep,digest = (ops_workbench_demo or "").rpartition(".")
        persona,_,expires = role.partition(":")
        if (not sep or not expires.isascii() or not expires.isdecimal() or len(expires) > 11
                or int(expires)<time.time() or persona not in ACTORS or not re.fullmatch(r"[0-9a-f]{64}",digest)
                or not hmac.compare_digest(sign(role),digest)):
            raise HTTPException(401,"데모 역할을 선택해 주세요.")
        return ACTORS[persona]

    @app.exception_handler(DomainError)
    async def domain_error(_,exc):
        return JSONResponse({"code":exc.code,"detail":exc.message},status_code=exc.status)

    @app.middleware("http")
    async def response_headers(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method in {"POST","PUT","PATCH","DELETE"}:
            size = request.headers.get("content-length")
            if size is not None and (not size.isascii() or not size.isdecimal() or len(size)>6 or int(size)>16384):
                return JSONResponse({"detail":"요청 본문은 16 KiB까지 지원합니다."},status_code=413)
            if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
                return JSONResponse({"detail":"현재 앱 주소에서 다시 요청해 주세요."},status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path not in {"/docs","/redoc"}:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
            )
        return response

    @app.get("/api/health")
    def health():
        return {"status":"ok","version":__version__,"demo":True,"database":app.state.store.engine,
                "vector": "pgvector" if app.state.store.pgvector else "Python",
                "provider":app.state.workflows.model.name,"cloud_generation":use_gemini}

    @app.post("/api/demo/session")
    def session(payload: DemoLogin, response: Response):
        expires = int(time.time()) + 8*3600
        raw = f"{payload.persona}:{expires}"
        response.set_cookie(COOKIE,f"{raw}.{sign(raw)}",max_age=8*3600,httponly=True,samesite="strict")
        return asdict(ACTORS[payload.persona])

    @app.get("/api/me")
    def me(actor: Actor = Depends(actor_from_cookie)):
        return asdict(actor)

    @app.get("/api/choices")
    def choices(actor: Actor = Depends(actor_from_cookie)):
        return {"sites":{key:names[0] for key,names in SITES.items()},
                "items":{key:names[0] for key,names in ITEMS.items()}}

    @app.get("/api/requests")
    def requests(actor: Actor = Depends(actor_from_cookie)):
        return app.state.store.list(actor)

    @app.post("/api/requests")
    def draft(payload: DraftInput, actor: Actor = Depends(actor_from_cookie)):
        if actor.role != "staff":
            raise DomainError("draft_forbidden","신청자 화면에서 새 요청을 만들 수 있습니다.",403)
        overrides = payload.model_dump(exclude={"key","question"})
        fingerprint = hashlib.sha256(json_value({"question":payload.question,"fields":overrides}).encode()).hexdigest()
        question = payload.question or "직접 입력한 장비 요청"
        return app.state.store.draft(actor,str(payload.key),fingerprint,question,
                                     lambda:app.state.workflows.analyze(payload.question,overrides,actor))

    @app.get("/api/requests/{request_id}")
    def get_request(request_id: str, actor: Actor = Depends(actor_from_cookie)):
        item = app.state.store.get(request_id,actor)
        if actor.role == "reviewer" and item["status"] == "draft":
            raise DomainError("request_missing","요청을 찾을 수 없습니다.",404)
        intent = item["analysis"]["intent"]
        live = app.state.store.stock(intent["site"],intent["sku"]) if intent["site"] and intent["sku"] else None
        reviewer = ACTORS["reviewer"]
        reviewer_name = reviewer.name if item["reviewed_by"] == reviewer.id else item["reviewed_by"]
        return item | {"audit":app.state.store.audit(actor,request_id),"current_inventory":live,"reviewer_name":reviewer_name}

    @app.post("/api/requests/{request_id}/submit")
    def submit(request_id: str, actor: Actor = Depends(actor_from_cookie)):
        return app.state.workflows.submit(request_id,actor)

    @app.post("/api/requests/{request_id}/decision")
    def review(request_id: str, payload: DecisionInput, actor: Actor = Depends(actor_from_cookie)):
        return app.state.workflows.review(request_id,actor,payload.approve,payload.note)

    @app.get("/api/inventory")
    def inventory(actor: Actor = Depends(actor_from_cookie)):
        return app.state.store.inventory()

    @app.post("/api/receipts/preview")
    def preview_receipts(payload: ReceiptInput, actor: Actor = Depends(actor_from_cookie)):
        return app.state.store.review_receipts(parse_receipts(payload.csv_text),actor)

    @app.post("/api/receipts/confirm")
    def confirm_receipts(payload: ReceiptInput, actor: Actor = Depends(actor_from_cookie)):
        return app.state.store.review_receipts(parse_receipts(payload.csv_text),actor,confirm=True)

    @app.get("/api/knowledge")
    def knowledge(q: str = "", actor: Actor = Depends(actor_from_cookie)):
        search = q.strip()[:300]
        return {"documents":documents(actor.role,app.state.store),"results":retrieve(search,actor.role,vector_store=app.state.store) if search else []}

    @app.post("/api/knowledge/documents",status_code=201)
    def publish_document(payload: DocumentInput, actor: Actor = Depends(actor_from_cookie)):
        if actor.role != "reviewer":
            raise DomainError("publish_forbidden","운영 승인자만 문서를 등록할 수 있습니다.",403)
        document = app.state.store.publish(build_document(payload))
        return {"id":document["id"],"title":document["title"],"version":document["version"]}

    @app.get("/api/audit")
    def audit(actor: Actor = Depends(actor_from_cookie)):
        return app.state.store.audit(actor)

    def report_reviewer(actor: Actor = Depends(actor_from_cookie)) -> Actor:
        if actor.role != "reviewer":
            raise DomainError("report_forbidden", "운영 승인자만 주간보고를 확인할 수 있습니다.", 403)
        return actor

    @app.get("/api/reports/weekly", dependencies=[Depends(report_reviewer)])
    def report(week: date | None = None):
        return weekly_report(app.state.store, week)

    @app.post("/api/reports/weekly/draft", dependencies=[Depends(report_reviewer)])
    def report_draft(week: date | None = None):
        return weekly_draft(app.state.store, app.state.workflows.model, week)

    def review_response(saved, current):
        result = saved | {"current_week_start":current}
        if saved["review"]["finalized_at"]:
            notification = app.state.store.weekly_notification(saved["week_start"])
            result["notification"] = notification | {"configured":bool(webhook_url)}
        return result

    def deliver_report(saved, *, retry=False):
        if webhook_url:
            store = app.state.store
            week = saved["week_start"]
            claim = store.claim_weekly_notification(week, retry=retry)
            if claim is not None:
                failure, status = send_weekly_webhook(webhook_url, webhook_token, saved)
                store.finish_weekly_notification(week, claim, failure, status)

    @app.get("/api/reports/weekly/review", dependencies=[Depends(report_reviewer)])
    def get_report_review(week: date | None = None):
        start, current = report_week(week)
        saved = app.state.store.weekly_review(start.isoformat())
        if saved is not None:
            return review_response(saved, current)
        return weekly_report(app.state.store, start)

    @app.post("/api/reports/weekly/review", dependencies=[Depends(report_reviewer)])
    def prepare_report_review(week: date | None = None):
        start, _ = report_week(week)
        store = app.state.store
        existing = store.weekly_review(start.isoformat())
        if existing is not None and existing["review"]["finalized_at"] is not None:
            raise DomainError("weekly_finalized", "이미 확정된 주간보고입니다.")
        snapshot = weekly_draft(store, app.state.workflows.model, start)
        return store.save_weekly_review(jsonable_encoder(snapshot))

    @app.post("/api/reports/weekly/finalize")
    def finalize_report_review(payload: WeeklyFinalization, actor: Actor = Depends(report_reviewer)):
        start, current = report_week(payload.week)
        finalized = app.state.store.finalize_weekly_review(
            start.isoformat(),payload.draft_id.hex,payload.edits,payload.note,actor,notify=bool(webhook_url),
        )
        deliver_report(finalized)
        return review_response(finalized, current)

    @app.post("/api/reports/weekly/notification", dependencies=[Depends(report_reviewer)])
    def send_report_notification(week: date):
        start, current = report_week(week)
        saved = app.state.store.weekly_review(start.isoformat())
        if saved is None or not saved["review"]["finalized_at"]:
            raise DomainError("weekly_report_required", "확정한 주간보고만 보낼 수 있습니다.")
        if not webhook_url:
            raise DomainError("weekly_webhook_unconfigured", "확정 알림의 수신 주소를 먼저 설정해 주세요.")
        deliver_report(saved, retry=True)
        return review_response(saved, current)

    @app.get("/api/evaluation")
    def evaluation(actor: Actor = Depends(actor_from_cookie)):
        return app.state.evaluation

    @app.post("/api/evaluation/workflows", dependencies=[Depends(report_reviewer)])
    def workflow_evaluation():
        return run_workflow_verification()

    if ASSETS.joinpath("assets").is_dir():
        app.mount("/assets",StaticFiles(directory=ASSETS/"assets"),name="assets")

    @app.get("/",include_in_schema=False)
    def index():
        if not ASSETS.joinpath("index.html").is_file():
            raise HTTPException(503,"프런트엔드 빌드가 필요합니다. README 실행 방법을 확인해 주세요.")
        return FileResponse(ASSETS/"index.html",media_type="text/html")

    return app
