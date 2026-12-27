"""Run reproducible business workflow cases against an isolated demo database."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from .demo_data import seed_decision_demo
from .domain import ACTORS
from .model import Model
from .store import Store
from .weekly_draft import weekly_draft
from .workflow import Workflows


class TimeoutModel(Model):
    def __init__(self):
        super().__init__()
        self.client = True
        self.name = "gemini-3.6-flash"

    def invoke(self, *_args, **_kwargs):
        raise TimeoutError("Simulated provider timeout")


def case(title, checks, steps):
    return {
        "title":title,
        "passed":all(expected == actual for _,expected,actual in checks),
        "steps":steps,
        "checks":[{"label":label,"expected":expected,"actual":actual,"passed":expected==actual}
                  for label,expected,actual in checks],
    }


def run_workflow_verification():
    requester, reviewer = ACTORS["requester"], ACTORS["reviewer"]
    with TemporaryDirectory(prefix="processax-verify-") as root:
        store = Store(Path(root))
        with closing(Workflows(store, Model())) as workflows:
            missing = workflows.analyze("모니터 1대 신청",{},requester)
            limit = workflows.analyze("서울 모니터 5대 신청",{},requester)
            seed_decision_demo(store)
            requests = sorted(store.list(reviewer),key=lambda row:row["question"])
            first,second = [workflows.review(row["id"],reviewer,True,"재고 재확인 검증") for row in requests]
            event = next(event for event in store.audit(reviewer,second["id"]) if event["event"] == second["status"])
            retry_stock = event["metadata"].get("inventory_check", {}).get("available_before")
            normal = weekly_draft(store,Model(),None)
            fallback = weekly_draft(store,TimeoutModel(),normal["week_start"])

    missing_steps = [step["step"] for step in missing["trace"]]
    rule_steps = [step["step"] for step in limit["trace"]]
    old_version_found = any(source["ref"].startswith("ASSET-v2/") for source in limit["evidence"])
    fallback_proofs = [[source["ref"] for source in action["sources"]] for action in fallback["draft"]["actions"]]
    normal_proofs = [[source["ref"] for source in action["sources"]] for action in normal["draft"]["actions"]]
    cases = [
        case("사업장 누락", [
            ("처리 경로","clarify",missing["route"]),
            ("누락 항목",["사업장"],missing["missing"]),
            ("재고 도구 호출",False,"read_inventory" in missing_steps),
        ], missing_steps),
        case("현행 지급 한도", [
            ("처리 경로","limit",limit["route"]),
            ("적용 규정",["ASSET-v3/eligibility"],limit["policy_refs"]),
            ("구버전 지급 규정 포함",False,old_version_found),
        ], rule_steps),
        case("마지막 재고 승인", [
            ("첫 처리","reserved",first["status"]),
            ("두 번째 처리","stock_conflict",second["status"]),
            ("두 번째 요청 분석 시 가용",1,second["analysis"]["inventory"]["available"]),
            ("두 번째 요청 승인 직전 가용",0,retry_stock),
            ("두 번째 예약 수량",0,event["metadata"].get("reserved_qty")),
        ], [step["step"] for step in second["analysis"]["trace"]] + ["human_approval"] +
           (["inventory_recheck"] if retry_stock is not None else []) + ["audit_event"]),
        case("Gemini 응답 시간 초과", [
            ("초안 유형","rules_fallback",fallback["draft"]["provider"]),
            ("확정 전 집계",normal["counts"],fallback["counts"]),
            ("후속 조치 규정 근거",normal_proofs,fallback_proofs),
        ], ["weekly_activity","policy_retrieval","simulated_timeout","rules_fallback"]),
    ]
    return {"dataset":"가상 운영 사례","cases":cases,"passed":sum(item["passed"] for item in cases)}
