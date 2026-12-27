"""LangGraph policy/inventory analysis and durable human approval."""
from contextlib import ExitStack
from time import perf_counter
from typing import Literal, TypedDict

from langchain_core.tools import StructuredTool
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .domain import ACTORS, Actor, DomainError, MAX_BY_ITEM, TERMINAL
from .retrieval import canonical, retrieve
from .store import now


class InventoryLookup(BaseModel):
    site: Literal["seoul","daejeon"]
    sku: Literal["MON-24","LAP-14","KEY-01","DOC-01"]


class AnalysisState(TypedDict, total=False):
    question: str
    overrides: dict
    role: str
    intent: dict
    provider: str
    evidence: list
    inventory: dict | None
    inventory_checked_at: str
    policy_refs: list[str]
    route: str
    message: str
    missing: list
    summary: dict | None
    trace: list


class ApprovalState(TypedDict, total=False):
    request_id: str
    route: str
    decision: dict
    resulting_status: str


def timed(state, name, start, **data):
    entry = {"step":name,"duration_ms":round((perf_counter()-start)*1000,2)}
    return data | {"trace":[*state.get("trace",[]),entry]}


class Workflows:
    def __init__(self, store, model):
        self.store = store
        self.model = model
        self.inventory_tool = StructuredTool.from_function(
            func=store.stock,name="lookup_inventory",args_schema=InventoryLookup,
            description="Read the synthetic inventory for one known site and SKU.",
        )
        self.stack = ExitStack()
        if store.dsn:
            from langgraph.checkpoint.postgres import PostgresSaver
            saver = self.stack.enter_context(PostgresSaver.from_conn_string(store.dsn))
            saver.setup()
        else:
            saver = self.stack.enter_context(SqliteSaver.from_conn_string(str(store.root/"workflow.sqlite3")))
            saver.setup()
        self.checkpointer = saver
        analysis = StateGraph(AnalysisState)
        analysis.add_node("understand",self.understand)
        analysis.add_node("policy",self.policy)
        analysis.add_node("stock",self.stock)
        analysis.add_node("decision",self.route)
        analysis.add_node("explain",self.explain)
        analysis.add_edge(START,"understand")
        analysis.add_edge("understand","policy")
        analysis.add_conditional_edges("policy",self.can_check_stock,{"lookup":"stock","skip":"decision"})
        analysis.add_edge("stock","decision")
        analysis.add_edge("decision","explain")
        analysis.add_edge("explain",END)
        self.analysis = analysis.compile()
        approval = StateGraph(ApprovalState)
        approval.add_node("await_reviewer",self.await_reviewer)
        approval.add_node("persist_decision",self.persist_decision)
        approval.add_edge(START,"await_reviewer")
        approval.add_edge("await_reviewer","persist_decision")
        approval.add_edge("persist_decision",END)
        self.approvals = approval.compile(checkpointer=saver)

    def close(self):
        self.stack.close()

    def understand(self,state):
        start = perf_counter()
        intent, provider = self.model.parse(state["question"],state["overrides"])
        return timed(state,"interpret",start,intent=intent.model_dump(),provider=provider)

    def policy(self,state):
        start = perf_counter()
        evidence = retrieve(state["question"],state["role"],limit=3,vector_store=self.store)
        return timed(state,"retrieve_policy",start,evidence=evidence)

    @staticmethod
    def can_check_stock(state):
        intent = state["intent"]
        return "lookup" if intent["site"] and intent["sku"] and not intent["ambiguous"] else "skip"

    def stock(self,state):
        start = perf_counter()
        intent = state["intent"]
        quantity = self.inventory_tool.invoke({"site":intent["site"],"sku":intent["sku"]})
        return timed(state,"read_inventory",start,inventory=quantity,inventory_checked_at=now())

    def route(self,state):
        start = perf_counter()
        intent = state["intent"]
        inventory = state.get("inventory")
        evidence = state["evidence"]
        missing = [label for key,label in (("site","사업장"),("sku","장비"),("quantity","수량"))
                   if not intent[key]]
        route = "clarify"
        refs = []
        if intent["ambiguous"]:
            message = "요청에 여러 후보가 있습니다. 화면에서 사업장·장비·수량을 명확히 지정해 주세요."
        elif missing and not any(intent[key] for key in ("site","sku","quantity")):
            route = "policy_only" if evidence else "no_evidence"
            message = ("관련 규정을 찾았습니다. 장비 요청을 만들려면 사업장·장비·수량을 입력해 주세요."
                       if evidence else "현재 등록된 문서에서 관련 규정을 찾지 못했습니다.")
        elif missing:
            message = "요청을 계속하려면 " + ", ".join(missing) + "을 확인해 주세요."
        elif intent["quantity"] > MAX_BY_ITEM[intent["sku"]]:
            route,refs = "limit",["ASSET-v3/eligibility"]
            message = f'정책 한도를 초과했습니다. 해당 장비는 한 요청에 최대 {MAX_BY_ITEM[intent["sku"]]}개까지 신청할 수 있습니다.'
        elif inventory is None:
            route = "no_evidence"
            message = "해당 사업장과 장비의 등록된 재고가 없습니다."
        elif inventory["available"] < intent["quantity"]:
            route,refs = "purchase",["BUY-v2/shortage","SITE-v1/availability"]
            message = f'가용 수량은 {inventory["available"]}개입니다. 구매 검토 요청을 제출할 수 있습니다.'
        else:
            route,refs = "allocate",["ASSET-v3/eligibility","ASSET-v3/approval","SITE-v1/availability"]
            message = f'현재 {inventory["available"]}개가 가용합니다. 제출 후 운영 승인자가 재고를 다시 확인합니다.'
        if refs:
            evidence = [canonical(ref) for ref in refs] + [entry for entry in evidence if entry["ref"] not in refs]
        return timed(state,"apply_rules",start,route=route,evidence=evidence[:4],message=message,
                     missing=missing,inventory=inventory,policy_refs=refs)

    def explain(self,state):
        start = perf_counter()
        summary = self.model.summarize(state["question"],state["evidence"]) if state["question"] else None
        if not self.model.client:
            return {"summary":None}
        return timed(state,"gemini_policy_summary" if summary else "summary_fallback",start,summary=summary)

    def analyze(self,question,overrides,actor: Actor):
        return self.analysis.invoke({"question":question,"overrides":overrides,"role":actor.role})

    @staticmethod
    def config(request_id):
        return {"configurable":{"thread_id":"review:"+request_id}}

    @staticmethod
    def await_reviewer(state):
        decision = interrupt({"request_id": state["request_id"], "current_step": "human_approval",
                              "route": state["route"]})
        return {"decision":decision}

    def persist_decision(self,state):
        decision = state["decision"]
        actor = ACTORS["reviewer"]
        if decision["actor"] != actor.id:
            raise DomainError("review_forbidden","운영 승인자만 처리할 수 있습니다.",403)
        result = self.store.decide(state["request_id"],actor,decision["approve"],decision["note"])
        return {"resulting_status":result["status"]}

    def ensure_parked(self,request):
        config = self.config(request["id"])
        state = self.approvals.get_state(config)
        if not state.values:
            self.approvals.invoke({"request_id":request["id"],"route":request["analysis"]["route"]},config)
        return config

    def submit(self,request_id,actor):
        with self.store.workflow_lock(request_id):
            draft = self.store.submit(request_id,actor)
            if draft["status"] == "pending":
                self.ensure_parked(draft)
            return draft

    def review(self,request_id,actor,approve,note):
        if actor.role != "reviewer":
            raise DomainError("review_forbidden","운영 승인자만 처리할 수 있습니다.",403)
        with self.store.workflow_lock(request_id):
            request = self.store.get(request_id,actor)
            if request["status"] in TERMINAL:
                return request
            if request["status"] != "pending":
                raise DomainError("not_pending","제출된 요청만 검토할 수 있습니다.")
            config = self.ensure_parked(request)
            checkpoint = self.approvals.get_state(config)
            if checkpoint.next == ("persist_decision",):
                # Recover the decision already persisted in a checkpoint before a process failure.
                self.approvals.invoke(None,config)
            else:
                self.approvals.invoke(Command(resume={"actor":actor.id,"approve":approve,"note":note}),config)
            return self.store.get(request_id,actor)
