from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from fastapi.encoders import jsonable_encoder

from opsworkbench.app import create_app
from opsworkbench.domain import ACTORS, DomainError
from opsworkbench.evaluate import evaluate
from opsworkbench.model import Model, ModelIntent, PolicySummary, baseline_intent
from opsworkbench.publication import DocumentInput, build_document
from opsworkbench.receipts import parse_receipts
from opsworkbench.retrieval import documents, retrieve
from opsworkbench.store import Store
from opsworkbench.weekly_draft import weekly_draft
from opsworkbench.weekly_report import weekly_report
from opsworkbench.workflow import Workflows


DEFAULT_QUERY = "서울 본사 입사자 두 명에게 모니터 한 대씩 지급해줘"
LAST_MONITOR = "대전 운영센터 모니터 1대 지급 신청"
REQUESTER = ACTORS["requester"]
REVIEWER = ACTORS["reviewer"]


@pytest.fixture
def system(tmp_path):
    store = Store(tmp_path)
    workflows = Workflows(store,Model())
    yield store,workflows
    workflows.close()


def add(store,workflows,query,actor=REQUESTER,client_key=None,fingerprint="first"):
    return store.draft(actor,client_key or uuid4().hex,fingerprint,query,lambda:workflows.analyze(query,{},actor))


@pytest.mark.parametrize(("text","expected"),[
    (DEFAULT_QUERY,("seoul","MON-24",2,False)),
    ("대전 노트북 한 대 신청",("daejeon","LAP-14",1,False)),
    ("서울 키보드 3개",("seoul","KEY-01",3,False)),
    ("대전 도킹 스테이션 2개",("daejeon","DOC-01",2,False)),
    ("서울 본사와 대전 모니터 한 대",(None,"MON-24",1,True)),
    ("서울 모니터 1대와 키보드 2개",("seoul",None,None,True)),
    ("대전 monitor 0개",("daejeon","MON-24",None,True)),
    ("대전 monitor 101개",("daejeon","MON-24",None,True)),
])
def test_extract(text,expected):
    intent = baseline_intent(text)
    assert (intent.site,intent.sku,intent.quantity,intent.ambiguous) == expected


@pytest.mark.parametrize(("text","expected"),[
    (DEFAULT_QUERY,"allocate"),
    ("대전 노트북 1대 신청","purchase"),
    ("서울 모니터 5대 지급","limit"),
    ("모니터 신청하고 싶어","clarify"),
    ("영화 아카데미 수상작 알아보기","no_evidence"),
    ("퇴사 장비 반납 절차","policy_only"),
])
def test_workflow_routes(system,text,expected):
    store,workflows = system
    assert workflows.analyze(text,{},REQUESTER)["route"] == expected


def test_publish_and_retrieve_current(system):
    store,workflows = system
    def publish(version,text):
        return store.publish(build_document(DocumentInput(code="TEAM-OPS",title="검토 업무 보충 안내",version=version,visibility="staff",markdown=text)))
    old = publish("1.0","## 보충 절차\n보충 업무에는 청람출입표와 보관 담당 확인이 필요하다.")
    saved = add(store,workflows,"청람출입표")
    assert any(source["doc_id"] == old["id"] for source in saved["analysis"]["evidence"])
    current = publish("2.0","## 최신 보충 절차\n보충 업무에는 청람출입표와 책무 담당 확인이 필요하다.")
    refs = [item["doc_id"] for item in retrieve("청람출입표","staff",vector_store=store)]
    assert current["id"] in refs
    assert old["id"] not in refs
    assert store.get(saved["id"],REQUESTER)["analysis"] == saved["analysis"]
    assert any(doc["id"]==old["id"] and not doc["current"] for doc in documents("staff",store))
    with pytest.raises(DomainError,match="이미 등록"):
        publish("2.0","## 테스트\n같은 버전의 다른 문서가 앞선 규정을 덮어쓰는지 확인한다.")


def test_retrieval_excludes_old_version_and_staff_private_sections():
    docs = retrieve("모니터 지급 한도 재고",limit=7)
    assert docs[0]["ref"] == "ASSET-v3/eligibility"
    assert all("ASSET-v2" not in part["ref"] for part in docs)
    assert all("AUDIT-v1" not in part["ref"] for part in retrieve("감사 타임라인 audit",limit=8))
    assert retrieve("반려 시각 감사 로그","reviewer")[0]["ref"] == "AUDIT-v1/log"


def test_benchmark_reports_both_search_modes():
    result = evaluate()
    assert result["case_count"] == 32
    assert result["modes"]["hybrid"]["hit_at_3"] >= result["modes"]["lexical"]["hit_at_3"]
    assert result["modes"]["hybrid"]["wrong_version_results"] == 0
    assert result["modes"]["hybrid"]["restricted_results"] == 0


def test_durable_checkpoint_restart(tmp_path):
    store = Store(tmp_path)
    first = Workflows(store,Model())
    draft = add(store,first,DEFAULT_QUERY)
    first.submit(draft["id"],REQUESTER)
    assert first.approvals.get_state(first.config(draft["id"])).next == ("await_reviewer",)
    first.close()

    second = Workflows(Store(tmp_path),Model())
    try:
        result = second.review(draft["id"],REVIEWER,True,"검토 완료")
        assert result["status"] == "reserved"
        assert second.approvals.get_state(second.config(draft["id"])).values["resulting_status"] == "reserved"
        assert second.store.stock("seoul","MON-24")["reserved"] == 5
    finally:
        second.close()


def test_duplicate_draft_and_conflicting_retry(system):
    store,workflows = system
    first = add(store,workflows,DEFAULT_QUERY,client_key="same")
    second = add(store,workflows,DEFAULT_QUERY,client_key="same")
    assert first["id"] == second["id"]
    assert len(store.audit(REQUESTER,first["id"])) == 1
    with pytest.raises(DomainError,match="동일 요청 키"):
        add(store,workflows,LAST_MONITOR,client_key="same",fingerprint="other")


def test_duplicate_approval_is_idempotent(system):
    store,workflows = system
    draft = add(store,workflows,DEFAULT_QUERY)
    workflows.submit(draft["id"],REQUESTER)
    first = workflows.review(draft["id"],REVIEWER,True,"검토 완료")
    second = workflows.review(draft["id"],REVIEWER,True,"버튼 한 번 더 누름")
    assert first == second
    assert store.stock("seoul","MON-24")["reserved"] == 5
    assert sum(event["event"]=="reserved" for event in store.audit(REVIEWER,draft["id"])) == 1


def test_purchase_review_does_not_reserve(system):
    store,workflows = system
    item = add(store,workflows,"대전 노트북 1대 신청")
    assert item["analysis"]["inventory"]["available"] == 0
    assert "BUY-v2/shortage" in item["analysis"]["policy_refs"]
    workflows.submit(item["id"],REQUESTER)
    result = workflows.review(item["id"],REVIEWER,True,"구매 부서 확인")
    assert result["status"] == "purchase_review"
    assert store.stock("daejeon","LAP-14")["reserved"] == 1


def test_rejection_does_not_reserve(system):
    store,workflows = system
    item = add(store,workflows,DEFAULT_QUERY)
    workflows.submit(item["id"],REQUESTER)
    result = workflows.review(item["id"],REVIEWER,False,"지급 대상 확인 필요")
    assert result["status"] == "rejected"
    assert store.stock("seoul","MON-24")["reserved"] == 3


def test_reviewer_and_requester_permissions(system):
    store,workflows = system
    draft = add(store,workflows,DEFAULT_QUERY)
    with pytest.raises(DomainError):
        workflows.submit(draft["id"],REVIEWER)
    workflows.submit(draft["id"],REQUESTER)
    with pytest.raises(DomainError):
        workflows.review(draft["id"],REQUESTER,True,"")


def assert_concurrent_reservation(store,workflows):
    drafts = [add(store,workflows,LAST_MONITOR) for _ in range(2)]
    assert [draft["analysis"]["inventory"]["available"] for draft in drafts] == [1,1]
    for draft in drafts:
        workflows.submit(draft["id"],REQUESTER)
    with ThreadPoolExecutor(max_workers=2) as pool:
        actions = [pool.submit(workflows.review,draft["id"],REVIEWER,True,"동시 요청") for draft in drafts]
        results = {operation.result(timeout=15)["status"] for operation in actions}
    assert results == {"reserved","stock_conflict"}
    assert store.stock("daejeon","MON-24")["available"] == 0
    events = {event["event"]:event["metadata"] for event in store.audit(REVIEWER)}
    assert events["reserved"]["reserved_qty"] == 1 and events["stock_conflict"]["reserved_qty"] == 0
    assert events["reserved"]["inventory_check"] == {"available_before":1,"available_after":0}
    assert events["stock_conflict"]["inventory_check"] == {"available_before":0,"available_after":0}


def test_last_available_stock_cannot_be_double_booked(system):
    assert_concurrent_reservation(*system)


def test_postgres_pgvector_and_two_workers(tmp_path,monkeypatch):
    pytest.importorskip("pgserver")
    from scripts.postgres_fixture import postgres_fixture
    with postgres_fixture() as dsn:
        first = Store(tmp_path/"one",dsn)
        second = Store(tmp_path/"two",dsn)
        assert first.engine == "PostgreSQL" and first.pgvector
        assert evaluate(first)["vector_backend"] == "pgvector"
        first.publish(build_document(DocumentInput(code="PG-MEMO",title="포트폴리오 가상 표준",version="1.0",
                                                    visibility="staff",markdown="## 운영 절차\n남정지원표의 처리 절차를 명시한 가상 기준입니다.")))
        assert retrieve("남정지원표","staff",vector_store=second)[0]["doc_id"] == "SUP-PG-MEMO-v1.0"
        w1,w2 = Workflows(first,Model()),Workflows(second,Model())
        try:
            monkeypatch.setattr("opsworkbench.store.now",lambda:"2026-01-06T00:00:00.000000+00:00")
            requests = [add(first,w1,LAST_MONITOR),add(second,w2,LAST_MONITOR)]
            for item in requests:
                w1.submit(item["id"],REQUESTER)
            with ThreadPoolExecutor(max_workers=2) as pool:
                work = [pool.submit(engine.review,row["id"],REVIEWER,True,"동시 승인")
                        for row,engine in zip(requests,[w1,w2])]
                assert {future.result(timeout=15)["status"] for future in work} == {"reserved","stock_conflict"}
                assert first.stock("daejeon","MON-24")["available"] == 0
            decisions = {event["event"]:event["metadata"] for event in second.audit(REVIEWER)}
            assert decisions["reserved"]["inventory_check"] == {"available_before":1,"available_after":0}
            assert decisions["stock_conflict"]["inventory_check"] == {"available_before":0,"available_after":0}
            report = weekly_report(second,date(2026,1,5))
            assert report["counts"] == {"received":2,"processed":2,"pending":0}
            assert report["outcomes"]["stock_conflict"] == 1
            draft = first.save_weekly_review(jsonable_encoder(weekly_draft(first,Model(),date(2026,1,5))))
            draft_id = draft["review"]["draft_id"]

            def attempt_finalize(store,note):
                try:
                    return store.finalize_weekly_review("2026-01-05",draft_id,{},note,REVIEWER,notify=True)
                except DomainError as exc:
                    assert exc.code == "weekly_finalized"
                    return None

            with ThreadPoolExecutor(max_workers=2) as pool:
                attempts = [pool.submit(attempt_finalize,store,note)
                            for store,note in ((first,"첫 검토"),(second,"두 번째 검토"))]
                [winner] = [result for future in attempts if (result := future.result(timeout=15)) is not None]
                assert winner["review"]["finalized_by"] == REVIEWER.id
                assert first.weekly_review("2026-01-05") == winner
                claims = [pool.submit(store.claim_weekly_notification,"2026-01-05") for store in (first,second)]
                assert sum(future.result(timeout=15) is not None for future in claims) == 1
                assert second.weekly_notification("2026-01-05")["attempts"] == 1

            purchase = add(first,w1,"대전 노트북 1대 신청")
            w1.submit(purchase["id"],REQUESTER)
            assert w1.review(purchase["id"],REVIEWER,True,"구매 검토")["status"] == "purchase_review"
            files = [parse_receipts("receipt_id,request_id,site,sku,quantity\n"
                                    f'{name},{purchase["id"]},daejeon,LAP-14,1') for name in ("PG-IN-1","PG-IN-2")]
            with ThreadPoolExecutor(max_workers=2) as pool:
                operations = [pool.submit(store.review_receipts, rows, REVIEWER, confirm=True)
                              for store,rows in zip((first,second),files)]
                results = [operation.result(timeout=15) for operation in operations]
            assert sorted(row["confirmed_count"] for row in results) == [0,1]
            assert sorted(row["invalid_count"] for row in results) == [0,1]
            assert second.stock("daejeon","LAP-14")["available"] == 1
        finally:
            w1.close()
            w2.close()


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path,enable_gemini=False),base_url="http://localhost") as browser:
        yield browser


def test_app_reads_local_dotenv_with_shell_precedence(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("OPS_ENABLE_GEMINI","OPS_GEMINI_MODEL","GOOGLE_API_KEY","OPS_DATABASE_URL"):
        monkeypatch.delenv(name,raising=False)
    (tmp_path/".env").write_text(
        "OPS_ENABLE_GEMINI=1\nOPS_GEMINI_MODEL=gemini-from-file\nGOOGLE_API_KEY=example-file-key\n",
        encoding="utf-8-sig",
    )
    observed = []

    def fake_model(key,model_name):
        observed.append((key,model_name))
        model = Model()
        model.name = model_name
        return model

    monkeypatch.setattr("opsworkbench.app.Model",fake_model)
    with TestClient(create_app(tmp_path),base_url="http://localhost") as browser:
        health = browser.get("/api/health").json()
        assert health["cloud_generation"] is True
        assert health["provider"] == "gemini-from-file"
        assert "example-file-key" not in str(health)

    monkeypatch.setenv("GOOGLE_API_KEY","example-shell-key")
    monkeypatch.setenv("OPS_GEMINI_MODEL","gemini-from-shell")
    with TestClient(create_app(tmp_path),base_url="http://localhost") as browser:
        assert browser.get("/api/health").json()["provider"] == "gemini-from-shell"
    assert observed == [("example-file-key","gemini-from-file"),("example-shell-key","gemini-from-shell")]


def session(client,persona="requester"):
    return client.post("/api/demo/session",json={"persona":persona})


def test_api_role_and_csrf(client):
    assert client.get("/api/inventory").status_code == 401
    assert client.post("/api/demo/session",json={"persona":"reviewer"},
                      headers={"Origin":"https://invalid.example"}).status_code == 403
    assert session(client).status_code == 200
    assert client.get("/api/inventory").status_code == 200


def test_approval_api_end_to_end(client):
    session(client)
    row = client.post("/api/requests",json={"key":str(uuid4()),"question":DEFAULT_QUERY}).json()
    request_id = row["id"]
    assert client.post(f"/api/requests/{request_id}/submit",json={}).json()["status"] == "pending"
    assert client.post(f"/api/requests/{request_id}/decision",json={"approve":True}).status_code == 403
    session(client,"reviewer")
    reply = client.post(f"/api/requests/{request_id}/decision",json={"approve":True,"note":"시연 승인"})
    assert reply.json()["status"] == "reserved"
    assert client.get(f"/api/requests/{request_id}").json()["audit"][0]["event"] == "reserved"


def test_weekly_report_uses_korean_week_and_past_backlog(client,monkeypatch):
    endpoint = "/api/reports/weekly"
    assert client.get(endpoint).status_code == 401
    session(client)
    assert client.get(endpoint).status_code == 403
    stamp = "2026-01-09T03:00:00.000000+00:00"
    monkeypatch.setattr("opsworkbench.store.now",lambda:stamp)

    def draft(question=DEFAULT_QUERY):
        return client.post("/api/requests",json={"key":str(uuid4()),"question":question}).json()["id"]

    still_pending = draft()
    crosses_week = draft()
    unsubmitted = draft()
    for request_id in (still_pending,crosses_week):
        assert client.post(f"/api/requests/{request_id}/submit",json={}).json()["status"] == "pending"

    stamp = "2026-01-11T15:00:00.000000+00:00"  # The next Monday at 00:00 KST.
    purchase = draft("대전 노트북 1대 신청")
    assert client.post(f"/api/requests/{purchase}/submit",json={}).json()["status"] == "pending"
    session(client,"reviewer")
    for request_id in (crosses_week,purchase,crosses_week):
        assert client.post(f"/api/requests/{request_id}/decision",json={"approve":True}).status_code == 200

    past = client.get(endpoint,params={"week":"2026-01-05"}).json()
    assert past["week_end"] == "2026-01-11"
    assert past["counts"] == {"received":2,"processed":0,"pending":2}
    assert {row["request_id"] for row in past["evidence"]["pending"]} == {still_pending,crosses_week}
    assert all(row["event"] == "submitted" for row in past["evidence"]["pending"])
    assert unsubmitted not in str(past)
    later = client.get(endpoint,params={"week":"2026-01-12"}).json()
    assert later["counts"] == {"received":1,"processed":2,"pending":1}
    assert later["outcomes"] == {"reserved":1,"purchase_review":1,"rejected":0,"stock_conflict":0}
    proof = next(row for row in later["evidence"]["processed"] if row["request_id"] == crosses_week)
    original = client.get(f"/api/requests/{crosses_week}").json()["audit"]
    assert any(row["id"] == proof["id"] and row["created_at"] == proof["created_at"] for row in original)
    assert client.get(endpoint).status_code == 200
    assert client.get(endpoint,params={"week":"2026-01-13"}).status_code == 422


@pytest.mark.parametrize("variant", ["valid", "wrong_source", "invented_topic", "number", "timeout", "invalid_key", "gateway_timeout"])
def test_weekly_draft_is_grounded_and_keeps_database_counts(client,variant,caplog):
    endpoint = "/api/reports/weekly/draft"
    assert client.post(endpoint).status_code == 401
    session(client)
    assert client.post(endpoint).status_code == 403
    request_id = client.post("/api/requests",json={"key":str(uuid4()),
        "question":"대전 노트북 1대 신청 WEEKLY-PRIVATE"}).json()["id"]
    assert client.post(f"/api/requests/{request_id}/submit",json={}).json()["status"] == "pending"
    session(client,"reviewer")
    assert client.post(f"/api/requests/{request_id}/decision",json={"approve":True,"note":"WEEKLY-NOTE"}).json()["status"] == "purchase_review"
    client.post("/api/knowledge/documents",json={"title":"보충 규정","code":"WEEKLY-MEMO","version":"1.0",
        "visibility":"reviewer","markdown":"## 구매 검토\n견적과 구매 목적의 WEEKLY-SUPPLEMENT 값을 확인한다."}).raise_for_status()
    before = client.get("/api/reports/weekly").json()

    class DraftClient:
        def with_structured_output(self,schema):
            return self

        def invoke(self,messages,**kwargs):
            external = messages[-1][1]
            prompts.append(external)
            assert kwargs["timeout"] == 25 and kwargs["thinking_level"] == "minimal"
            if variant == "timeout":
                raise TimeoutError
            if variant == "invalid_key":
                provider_error = ValueError("raw provider response")
                provider_error.code = 400
                provider_error.details = {"error":{"details":[{"reason":"API_KEY_INVALID"}]}}
                raise RuntimeError("provider wrapper") from provider_error
            if variant == "gateway_timeout":
                provider_error = ValueError("raw provider response")
                provider_error.code = 504
                raise provider_error
            return {"actions":[{
                "topic":"reserved" if variant == "invented_topic" else "purchase_review",
                "text":"요청 99건을 발주하세요." if variant == "number" else "품목별 견적과 비용 코드를 확인하세요.",
                "sources":["AUDIT-v1/log" if variant == "wrong_source" else "BUY-v2/budget"],
            }]}

    prompts = []
    model = client.app.state.workflows.model
    model.client = DraftClient()
    model.name = "gemini-3.6-flash"
    result = client.post(endpoint).json()
    assert len(prompts) == 1
    assert not any(value in prompts[0] for value in (request_id,"WEEKLY-PRIVATE","WEEKLY-NOTE","WEEKLY-SUPPLEMENT"))
    assert set(json.loads(prompts[0])[0]["policies"]) == {"BUY-v2/shortage","BUY-v2/budget"}
    draft = result.pop("draft")
    assert result == before == client.get("/api/reports/weekly").json()
    assert draft["provider"] == ("gemini" if variant == "valid" else "rules_fallback")
    if variant in {"invalid_key", "gateway_timeout"}:
        reason = "api_key_invalid" if variant == "invalid_key" else "gateway_timeout"
        assert f"weekly draft unavailable: {reason}" in caplog.text
        assert "raw provider response" not in caplog.text
    [action] = draft["actions"]
    assert action["topic"] == "purchase_review" and action["count"] == 1
    assert action["events"] == before["evidence"]["processed"]
    assert any(source["ref"] == "BUY-v2/budget" for source in action["sources"])
    assert ("품목별 견적과 비용 코드를 확인하세요." == action["text"]) == (variant == "valid")


def test_decision_demo_keeps_the_inventory_seen_at_each_step(tmp_path):
    with TestClient(create_app(tmp_path,enable_gemini=False,decision_demo=True)) as browser:
        store = browser.app.state.store
        assert store.root != tmp_path and store.engine == "SQLite"
        session(browser,"reviewer")
        requests = browser.get("/api/requests").raise_for_status().json()
        assert len(requests) == 2
        for request in requests:
            analysis = request["analysis"]
            assert request["status"] == "pending" and analysis["route"] == "allocate"
            assert analysis["inventory"]["available"] == 1 and analysis["inventory_checked_at"]
            assert "ASSET-v3/approval" in analysis["policy_refs"]
            assert {rule["ref"] for rule in analysis["evidence"]} >= set(analysis["policy_refs"])
        first, second = [f'/api/requests/{row["id"]}' for row in requests]
        payload = {"approve":True,"note":"시연 검토"}
        assert browser.post(first+"/decision",json=payload).raise_for_status().json()["status"] == "reserved"
        assert browser.post(second+"/decision",json=payload).raise_for_status().json()["status"] == "stock_conflict"

        with store.connection(write=True) as con:
            store.execute(con,"UPDATE inventory SET on_hand=on_hand+3 WHERE site=? AND sku=?",("daejeon","MON-24"))
        for path, status, available in ((first,"reserved",1),(second,"stock_conflict",0)):
            detail = browser.get(path).raise_for_status().json()
            assert detail["analysis"]["inventory"]["available"] == 1
            assert detail["current_inventory"]["available"] == 3 and detail["reviewer_name"] == REVIEWER.name
            decision = next(event for event in detail["audit"] if event["event"] == status)
            assert decision["metadata"]["inventory_check"] == {"available_before":available,"available_after":0}


def test_weekly_demo_preserves_three_auditable_cases_after_provider_timeout(tmp_path, monkeypatch):
    def time_out(*args, **kwargs):
        raise TimeoutError

    app = create_app(root=tmp_path, enable_gemini=False, weekly_demo=True)
    with TestClient(app) as client:
        demo_root = app.state.store.root
        assert demo_root != tmp_path and app.state.store.engine == "SQLite"
        session(client, "reviewer")
        rows = client.get("/api/requests").json()
        assert {row["status"] for row in rows} == {"reserved", "purchase_review", "pending"}
        assert app.state.store.stock("seoul", "MON-24")["available"] == 7
        assert app.state.store.stock("daejeon", "LAP-14")["available"] == 0

        base = client.get("/api/reports/weekly").json()
        assert base["counts"] == {"received": 3, "processed": 2, "pending": 1}
        model = app.state.workflows.model
        monkeypatch.setattr(model, "client", object())
        monkeypatch.setattr(model, "invoke", time_out)
        review = client.post("/api/reports/weekly/review").raise_for_status().json()
        assert review["counts"] == base["counts"] and review["evidence"] == base["evidence"]
        assert review["draft"]["provider"] == "rules_fallback"
        actions = {action["topic"]: action for action in review["draft"]["actions"]}
        assert set(actions) == {"reserved", "purchase_review", "pending"}
        for row in rows:
            action = actions[row["status"]]
            assert action["count"] == 1 and action["sources"]
            event = action["events"][0]
            assert event["request_id"] == row["id"]
            audit = client.get(f'/api/requests/{row["id"]}').json()["audit"]
            assert event["id"] in {entry["id"] for entry in audit}
    assert not demo_root.exists() and not (tmp_path / "operations.sqlite3").exists()


def test_empty_weekly_draft_skips_provider(client):
    session(client,"reviewer")

    class UnexpectedProvider:
        def with_structured_output(self,schema):
            pytest.fail("An empty report should not call Gemini")

    client.app.state.workflows.model.client = UnexpectedProvider()
    assert client.post("/api/reports/weekly/draft").json()["draft"] == {"provider":"empty","actions":[]}


def test_weekly_review_finalizes_the_saved_snapshot_and_reopens(tmp_path,monkeypatch):
    start = "2026-01-05"
    params = {"week":start}
    review = "/api/reports/weekly/review"
    finalize = "/api/reports/weekly/finalize"
    monkeypatch.setattr("opsworkbench.store.now",lambda:"2026-01-07T04:00:00.000000+00:00")

    def submit(browser):
        payload = {"key":str(uuid4()),"question":DEFAULT_QUERY}
        request_id = browser.post("/api/requests",json=payload).json()["id"]
        assert browser.post(f"/api/requests/{request_id}/submit",json={}).status_code == 200

    with TestClient(create_app(tmp_path,enable_gemini=False),base_url="http://localhost") as browser:
        assert browser.post(review,params=params).status_code == 401
        session(browser)
        submit(browser)
        assert browser.post(review,params=params).status_code == 403
        assert browser.post(finalize,json={"week":start,"draft_id":str(uuid4())}).status_code == 403
        session(browser,"reviewer")
        old = browser.post(review,params=params).json()
        draft = browser.post(review,params=params).json()
        assert browser.get(review,params=params).json() == draft
        assert browser.post(finalize,json={"week":start,"draft_id":old["review"]["draft_id"]}).status_code == 409
        payload = {"week":start,"draft_id":draft["review"]["draft_id"],
                   "edits":{"pending":"운영 담당자와 장비 가용 여부를 다시 확인합니다."},"note":"팀 주간 회의에서 처리 예정"}
        assert browser.post(finalize,json=payload | {"edits":{"reserved":"이 그룹은 초안에 없습니다."}}).status_code == 422
        response = browser.post(finalize,json=payload)
        assert response.status_code == 200
        frozen = response.json()
        assert frozen["review"]["finalized_by"] == REVIEWER.id
        assert frozen["review"]["finalized_name"] == REVIEWER.name
        assert frozen["review"]["finalized_at"] == "2026-01-07T04:00:00.000000+00:00"
        assert frozen["review"]["note"] == payload["note"]
        assert frozen["draft"]["actions"][0]["text"] == payload["edits"]["pending"]
        assert frozen["draft"]["actions"][0]["sources"] == draft["draft"]["actions"][0]["sources"]
        assert browser.post(finalize,json=payload).json() == frozen
        assert browser.post(finalize,json=payload | {"note":"덮어쓸 수 없음"}).status_code == 409
        assert browser.post(review,params=params).status_code == 409
        session(browser)
        submit(browser)
        assert browser.get(review,params=params).status_code == 403

    with TestClient(create_app(tmp_path,enable_gemini=False),base_url="http://localhost") as restarted:
        session(restarted,"reviewer")
        assert restarted.get("/api/reports/weekly",params=params).json()["counts"]["received"] == 2
        assert restarted.get(review,params=params).json() == frozen
        assert frozen["counts"]["received"] == 1


def test_workflow_verification_uses_isolated_fixtures(tmp_path):
    with TestClient(create_app(tmp_path,enable_gemini=False)) as browser:
        endpoint = "/api/evaluation/workflows"
        session(browser)
        assert browser.post(endpoint).status_code == 403
        session(browser,"reviewer")
        before = browser.get("/api/inventory").json()
        result = browser.post(endpoint).raise_for_status().json()
        assert result["passed"] == len(result["cases"]) == 4
        assert all(case["passed"] and case["checks"] for case in result["cases"])
        assert browser.get("/api/requests").json() == []
        assert browser.get("/api/inventory").json() == before


def test_receipt_csv_validation_atomic_confirmation_and_replay(tmp_path):
    with TestClient(create_app(tmp_path,enable_gemini=False,weekly_demo=True)) as browser:
        session(browser,"reviewer")
        requests = browser.get("/api/requests").raise_for_status().json()
        purchase = next(row for row in requests if row["status"] == "purchase_review")
        request_id = purchase["id"]
        store = browser.app.state.store
        header = "\ufeffreceipt_id,request_id,site,sku,quantity"
        valid = f"IN-001,{request_id},daejeon,LAP-14,1"

        def post(action,*rows):
            return browser.post("/api/receipts/"+action,json={"csv_text":"\n".join((header,*rows))})

        session(browser)
        assert post("preview",valid).status_code == 403
        assert post("confirm",valid).status_code == 403
        session(browser,"reviewer")
        initial = store.stock("daejeon","LAP-14")
        assert post("preview").status_code == 422
        invalid = post("preview",f",,{request_id},UNKNOWN,0", f"IN-B,{request_id},nocity,LAP-14,1").raise_for_status().json()
        assert invalid["invalid_count"] == 2
        assert len(invalid["rows"][0]["errors"]) >= 3
        assert post("preview",valid,valid).raise_for_status().json()["invalid_count"] == 2
        mismatched = f"IN-002,{request_id},seoul,LAP-14,1"
        blocked = post("confirm",valid,mismatched).raise_for_status().json()
        assert blocked["invalid_count"] == 1 and blocked["confirmed_count"] == 0
        assert post("preview",valid).raise_for_status().json()["ready_count"] == 1
        assert store.stock("daejeon","LAP-14") == initial

        result = post("confirm",valid).raise_for_status().json()
        assert result["confirmed_count"] == 1 and result["rows"][0]["status"] == "confirmed"
        assert store.stock("daejeon","LAP-14")["available"] == initial["available"] + 1
        assert store.stock("daejeon","LAP-14")["reserved"] == initial["reserved"]
        assert post("confirm",valid).raise_for_status().json()["duplicate_count"] == 1
        assert post("confirm",valid[:-1]+"2").raise_for_status().json()["invalid_count"] == 1
        assert post("confirm",valid.replace("IN-001","IN-003")).raise_for_status().json()["invalid_count"] == 1
        pending_id = next(row["id"] for row in requests if row["status"] == "pending")
        assert post("preview",f"IN-004,{pending_id},daejeon,KEY-01,1").raise_for_status().json()["invalid_count"] == 1
        detail = browser.get(f"/api/requests/{request_id}").raise_for_status().json()
        assert detail["status"] == "purchase_review"
        assert [event["event"] for event in detail["audit"]].count("stock_received") == 1
        receipt = next(event for event in detail["audit"] if event["event"] == "stock_received")
        assert receipt["metadata"] == {"receipt_id":"IN-001","received_qty":1,"on_hand_after":initial["on_hand"]+1}
        assert browser.get("/api/reports/weekly").json()["counts"] == {"received":3,"processed":2,"pending":1}


def test_weekly_notification_uses_frozen_counts_and_retries_without_resending_success(tmp_path, monkeypatch):
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            envelope = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((envelope, self.headers["Idempotency-Key"], self.headers["Authorization"]))
            self.send_response(503 if len(received) == 1 else 200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1",0), Receiver) as receiver:
        thread = Thread(target=receiver.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setenv("OPS_WEEKLY_WEBHOOK_URL",f"http://127.0.0.1:{receiver.server_port}/report")
        monkeypatch.setenv("OPS_WEEKLY_WEBHOOK_TOKEN","test-secret")
        try:
            with TestClient(create_app(tmp_path,enable_gemini=False,weekly_demo=True)) as browser:
                week = browser.app.state.store.root
                session(browser,"reviewer")
                draft = browser.post("/api/reports/weekly/review").raise_for_status().json()
                start = draft["week_start"]
                params = {"week":start}
                notify = "/api/reports/weekly/notification"
                assert browser.post(notify,params=params).status_code == 409 and received == []
                payload = {"week":start,"draft_id":draft["review"]["draft_id"],"note":"PRIVATE-REVIEW"}
                finalized = browser.post("/api/reports/weekly/finalize",json=payload).raise_for_status().json()
                assert finalized["review"]["finalized_at"] and finalized["notification"]["status"] == "failed"
                assert finalized["notification"]["http_status"] == 503
                assert browser.post("/api/reports/weekly/finalize",json=payload).json() == finalized
                assert len(received) == 1

                session(browser)
                assert browser.post(notify,params=params).status_code == 403
                request = browser.post("/api/requests",json={"key":str(uuid4()),"question":DEFAULT_QUERY}).json()
                browser.post(f'/api/requests/{request["id"]}/submit').raise_for_status()
                session(browser,"reviewer")
                result = browser.post(notify,params=params).raise_for_status().json()
                assert result["notification"]["status"] == "sent" and result["notification"]["attempts"] == 2
                assert browser.post(notify,params=params).json() == result
                assert browser.get("/api/reports/weekly/review",params=params).json() == result
                assert browser.get("/api/reports/weekly",params=params).json()["counts"]["received"] == 4
                assert len(received) == 2 and received[0] == received[1]
                event, key, auth = received[0]
                assert event == {
                    "event":"weekly_report.finalized", "event_id":key, "report_id":payload["draft_id"],
                    "week_start":start, "week_end":draft["week_end"], "counts":{"received":3,"processed":2,"pending":1},
                }
                assert key == f'weekly_report.finalized:{payload["draft_id"]}' and auth == "Bearer test-secret"
            assert not week.exists()
        finally:
            receiver.shutdown()
            thread.join(timeout=5)


def test_unsubmitted_draft_is_private(client):
    session(client)
    row = client.post("/api/requests",json={"key":str(uuid4()),"question":DEFAULT_QUERY}).json()
    session(client,"reviewer")
    assert client.get(f'/api/requests/{row["id"]}').status_code == 404
    assert client.get("/api/requests").json() == []
    assert client.get("/api/audit").json() == []


def test_publish_permission_and_restricted_search(client):
    session(client)
    payload = {"title":"가상 비공개 문서","code":"TEST-MEMO","version":"1.0","visibility":"reviewer",
               "markdown":"## 가상 안내\n파랑새승인코드 시험 결과는 승인자 열람 문서입니다."}
    assert client.post("/api/knowledge/documents",json=payload).status_code == 403
    session(client,"reviewer")
    assert client.post("/api/knowledge/documents",json=payload).status_code == 201
    assert client.get("/api/knowledge",params={"q":"파랑새승인코드"}).json()["results"][0]["doc_id"]=="SUP-TEST-MEMO-v1.0"
    session(client)
    result = client.get("/api/knowledge",params={"q":"파랑새승인코드"}).json()
    assert not any(item["doc_id"]=="SUP-TEST-MEMO-v1.0" for item in result["results"])
    assert not any(item["id"]=="SUP-TEST-MEMO-v1.0" for item in result["documents"])


def test_invalid_inputs_are_rejected(client):
    session(client)
    assert client.post("/api/requests",json={"key":str(uuid4()),"site":"paris","sku":"MON-24","quantity":1}).status_code == 422
    assert client.post("/api/requests",json={"key":str(uuid4())}).status_code == 422


def test_mock_model_schema_and_reject_invented_sources():
    class FakeClient:
        def with_structured_output(self,schema):
            self.schema = schema
            return self

        def invoke(self,messages):
            if self.schema is ModelIntent:
                return {"site":"seoul","sku":"MON-24","quantity":99,"ambiguous":False}
            return PolicySummary(summary="확인된 규정",sources=["imaginary/source"])

    model = Model()
    model.client = FakeClient()
    intent,provider = model.parse(DEFAULT_QUERY,{})
    assert provider == "gemini"
    assert intent.quantity == 2
    assert model.summarize(DEFAULT_QUERY,[{"ref":"ASSET-v3/approval","excerpt":"승인 시 재확인"}]) is None


def test_mock_model_timeout_falls_back():
    class FakeClient:
        def with_structured_output(self,_):
            raise TimeoutError
    model = Model()
    model.client = FakeClient()
    intent,provider = model.parse(DEFAULT_QUERY,{})
    assert provider == "rules_fallback" and intent.quantity == 2


def test_mock_model_never_sends_supplemental_excerpt():
    calls = []
    class FakeClient:
        def with_structured_output(self,_):
            return self
        def invoke(self,messages):
            calls.append(messages)
            return PolicySummary(summary="규정 요약",sources=["ASSET-v3/approval"])
    model = Model()
    model.client = FakeClient()
    model.summarize("승인 방법",[
        {"ref":"ASSET-v3/approval","excerpt":"제출하고 승인"},
        {"ref":"SUP-TEAM-v1.0/p1","excerpt":"제공해서는 안 되는 보충 문서 원문","supplemental":True},
    ])
    assert "제공해서는" not in calls[0][1][1]
