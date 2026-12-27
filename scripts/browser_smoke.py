"""Drive the integrated UI using a local browser and PostgreSQL fixture."""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx
from playwright.sync_api import expect, sync_playwright

from scripts.postgres_fixture import postgres_fixture


def flow(url, executable=None, screenshots=None):
    with sync_playwright() as engine:
        browser = engine.chromium.launch(
            executable_path=executable,
            args=["--no-sandbox","--disable-dev-shm-usage","--single-process","--disable-gpu","--no-zygote"],
        )
        desktop = browser.new_page(viewport={"width":1440,"height":1000})
        errors, external = [], []
        desktop.on("pageerror",lambda error:errors.append(str(error)))
        desktop.on("request",lambda request:external.append(request.url) if not request.url.startswith(url) else None)
        desktop.goto(url)
        expect(desktop.get_by_role("heading",name="운영 요청 워크벤치")).to_be_visible()
        desktop.get_by_role("button",name="신규 입사자").click()
        desktop.get_by_role("button",name="규정과 재고 확인").click()
        expect(desktop.get_by_text("현재 9개가 가용합니다.",exact=False)).to_be_visible()
        expect(desktop.get_by_role("button",name="운영 승인자에게 제출")).to_be_enabled()
        desktop.get_by_text("지급 한도 · 제3조",exact=False).first.click()
        expect(desktop.get_by_text("직원은 모니터",exact=False).first).to_be_visible()
        if screenshots:
            desktop.screenshot(path=str(screenshots/"workbench.png"),full_page=True)
        desktop.get_by_role("button",name="운영 승인자에게 제출").click()
        expect(desktop.get_by_text("요청을 제출했습니다.",exact=False)).to_be_visible()
        desktop.get_by_label("데모 역할 전환").select_option("reviewer")
        expect(desktop.get_by_role("heading",name="요청 및 승인")).to_be_visible()
        desktop.get_by_role("button",name="서울 본사 입사자 두 명에게 모니터 한 대씩 지급해줘",exact=True).click()
        desktop.get_by_label("검토 메모").fill("입사자 장비 2대 확인")
        desktop.get_by_role("button",name="요청 승인").click()
        expect(desktop.locator(".detail-panel .status-reserved")).to_be_visible()
        expect(desktop.get_by_text("검토 메모 입사자 장비 2대 확인",exact=False)).to_be_visible()
        detail = desktop.locator(".detail-panel")
        expect(detail.get_by_role("heading",name="요청 판단 과정")).to_be_visible()
        values = detail.locator(".decision-values > div")
        expect(values.filter(has=desktop.get_by_text("승인 직전",exact=True)).locator("dd")).to_have_text("9개")
        expect(values.filter(has=desktop.get_by_text("승인 처리 직후",exact=True)).locator("dd")).to_have_text("7개")
        desktop.evaluate("window.print = () => {}")
        detail.get_by_role("button",name="검토서 PDF로 저장").click()
        desktop.emulate_media(media="print")
        review_sheet = desktop.get_by_role("article",name="인쇄용 장비 요청 검토서")
        expect(review_sheet.get_by_text("입사자 장비 2대 확인",exact=True)).to_be_visible()
        expect(review_sheet.get_by_text("ASSET-v3/approval",exact=False)).to_be_visible()
        expect(desktop.get_by_role("navigation",name="메인 메뉴")).to_be_hidden()
        assert desktop.pdf(path=str(screenshots/"request-review.pdf") if screenshots else None,
                           prefer_css_page_size=True).startswith(b"%PDF-")
        desktop.evaluate("window.dispatchEvent(new Event('afterprint'))")
        desktop.emulate_media(media="screen")
        expect(review_sheet).to_be_hidden()
        if screenshots:
            desktop.screenshot(path=str(screenshots/"approval.png"),full_page=True)

        desktop.get_by_role("link",name="주간보고").click()
        expect(desktop.get_by_text("장비 요청 1건을 접수했고, 1건을 검토 처리했습니다.",exact=False)).to_be_visible()
        expect(desktop.get_by_role("button",name="PDF로 저장")).to_have_count(0)
        desktop.get_by_role("button",name="후속 조치 초안 만들기").click()
        expect(desktop.get_by_text("규칙 기반",exact=True)).to_be_visible()
        desktop.get_by_text("검토 이력 · 제2조",exact=False).click()
        expect(desktop.get_by_text("운영 승인자는 요청 식별자",exact=False)).to_be_visible()
        desktop.get_by_text("근거 요청 1건 보기",exact=True).click()
        expect(desktop.locator(".weekly-event-list").get_by_text("감사 이벤트",exact=False)).to_be_visible()
        with desktop.expect_download() as report:
            desktop.get_by_role("button",name="Markdown 내려받기").click()
        report_text = report.value.path().read_text(encoding="utf-8")
        assert "예약 완료 1건" in report_text and "AUDIT-v1/log" in report_text
        desktop.get_by_role("button",name="이전 주").click()
        expect(desktop.get_by_text("장비 요청 0건을 접수했고, 0건을 검토 처리했습니다.",exact=False)).to_be_visible()
        desktop.get_by_role("button",name="다음 주").click()
        expect(desktop.get_by_text("규칙 기반",exact=True)).to_be_visible()
        desktop.get_by_label("집계 항목").select_option("processed")
        expect(desktop.get_by_role("table").get_by_text("예약 완료")).to_be_visible()
        if screenshots:
            desktop.screenshot(path=str(screenshots/"weekly-report.png"),full_page=True)
        desktop.get_by_role("table").get_by_role("button",name="#",exact=False).click()
        expect(desktop.locator(".detail-panel .status-reserved")).to_be_visible()
        desktop.get_by_role("link",name="주간보고").click()
        edited = "운영 담당자가 승인 이력을 확인했습니다."
        desktop.get_by_label("예약 완료 후속 조치").fill(edited)
        desktop.get_by_label("주간보고 검토 메모").fill("다음 팀 회의에 공유")
        desktop.get_by_role("button",name="주간보고 확정").click()
        expect(desktop.get_by_role("heading",name="주간보고 확정본",exact=True)).to_be_visible()
        desktop.reload()
        screen = desktop.locator("#root")
        expect(screen.get_by_text(edited,exact=True)).to_be_visible()
        expect(screen.get_by_text("다음 팀 회의에 공유",exact=True)).to_be_visible()
        expect(screen.get_by_text("확정 이도현",exact=False)).to_be_visible()
        with desktop.expect_download() as final_report:
            desktop.get_by_role("button",name="Markdown 내려받기").click()
        final_text = final_report.value.path().read_text(encoding="utf-8")
        assert all(fragment in final_text for fragment in ("확정본",edited,"AUDIT-v1/log","감사 이벤트"))
        desktop.evaluate("window.print = () => { window.printTitle = document.title }")
        desktop.get_by_role("button",name="PDF로 저장").click()
        assert desktop.evaluate("window.printTitle").endswith("_확정본")
        desktop.emulate_media(media="print")
        printed_report = desktop.get_by_role("article",name="인쇄용 주간보고 확정본")
        for fragment in (edited,"다음 팀 회의에 공유","확정","AUDIT-v1/log","감사 이력 근거"):
            expect(printed_report.get_by_text(fragment,exact=False).first).to_be_visible()
        expect(desktop.get_by_role("navigation",name="메인 메뉴")).to_be_hidden()
        pdf_path = str(screenshots/"weekly-final.pdf") if screenshots else None
        assert desktop.pdf(path=pdf_path,prefer_css_page_size=True).startswith(b"%PDF-")
        desktop.evaluate("window.dispatchEvent(new Event('afterprint'))")
        desktop.emulate_media(media="screen")
        expect(printed_report).to_be_hidden()
        if screenshots:
            desktop.screenshot(path=str(screenshots/"weekly-final.png"),full_page=True)

        desktop.get_by_role("link",name="재고 현황").click()
        row = desktop.get_by_role("row").filter(has_text="서울 본사").filter(has_text="MON-24")
        expect(row).to_contain_text("5개")
        expect(row).to_contain_text("7개")
        desktop.get_by_role("link",name="규정 문서").click()
        desktop.get_by_role("button",name="보충 문서 등록").click()
        desktop.get_by_label("문서 코드").fill("OPS-NEW")
        desktop.get_by_label("문서 제목").fill("가상 신청 보충 자료")
        desktop.get_by_label("Markdown 본문").fill("## 승인기록\n보랏빛등록코드를 사용하는 가상 별도 승인 안내문입니다.")
        desktop.get_by_role("button",name="검색용으로 등록").click()
        expect(desktop.get_by_text("현행 검색 문서에 등록했습니다.")).to_be_visible()
        desktop.get_by_label("규정 검색어").fill("보랏빛등록코드")
        desktop.get_by_role("button",name="검색",exact=True).click()
        expect(desktop.get_by_text("승인기록 · v1.0").first).to_be_visible()
        desktop.get_by_role("link",name="검색 평가").click()
        desktop.get_by_role("button",name="검증 실행").click()
        expect(desktop.get_by_text("4건 중 4건 통과",exact=True)).to_be_visible()
        desktop.get_by_text("마지막 재고 승인",exact=True).click()
        expect(desktop.get_by_text("두 번째 요청 승인 직전 가용",exact=True)).to_be_visible()
        expect(desktop.get_by_text("28/29",exact=True)).to_be_visible()
        expect(desktop.get_by_text("pgvector 벡터 연산",exact=True)).to_be_visible()
        if screenshots:
            desktop.screenshot(path=str(screenshots/"evaluation.png"),full_page=True)
        mobile = browser.new_page(viewport={"width":390,"height":844})
        mobile.context.clear_cookies()
        mobile.goto(url)
        expect(mobile.get_by_role("heading",name="운영 요청 워크벤치")).to_be_visible()
        def assert_fits_viewport():
            viewport = mobile.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
            assert viewport[0] == viewport[1],viewport
        assert_fits_viewport()
        mobile.get_by_role("button",name="메뉴 열기").click()
        mobile.get_by_role("link",name="재고 현황").click()
        expect(mobile.get_by_role("heading",name="재고 현황")).to_be_visible()
        assert_fits_viewport()
        role = mobile.get_by_label("데모 역할 전환")
        if role.input_value() != "requester":
            role.select_option("requester")
            expect(mobile.get_by_role("heading",name="운영 요청 워크벤치")).to_be_visible()
        expect(role).to_have_value("requester")
        expect(mobile.get_by_role("link",name="주간보고",include_hidden=True)).to_have_count(0)
        role.select_option("reviewer")
        expect(mobile.get_by_role("heading",name="요청 및 승인")).to_be_visible()
        mobile.get_by_role("button",name="메뉴 열기").click()
        mobile.get_by_role("link",name="주간보고").click()
        expect(mobile.get_by_role("button",name="Markdown 내려받기")).to_be_visible()
        assert_fits_viewport()
        assert not errors and not external,(errors,external)
        print(f"Chromium {browser.version}: desktop and mobile workflow passed; 0 JS page errors, 0 off-origin browser requests.")
        browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium")
    parser.add_argument("--screenshot-dir",type=Path)
    args = parser.parse_args()
    if args.screenshot_dir:
        args.screenshot_dir.mkdir(parents=True,exist_ok=True)
    with postgres_fixture() as uri, TemporaryDirectory() as scratch:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port = sock.getsockname()[1]
        url=f"http://127.0.0.1:{port}"
        env=os.environ | {"OPS_DATA_DIR":scratch,"OPS_DATABASE_URL":uri,"OPS_ENABLE_GEMINI":"0"}
        with (Path(scratch)/"app.log").open("w+") as log:
            server=subprocess.Popen([sys.executable,"-m","opsworkbench","--port",str(port)],
                                    env=env,stdout=log,stderr=subprocess.STDOUT,text=True)
            try:
                for _ in range(100):
                    try:
                        response = httpx.get(url+"/api/health",trust_env=False,timeout=1.5)
                        health = response.json()
                        assert health["database"]=="PostgreSQL" and health["vector"]=="pgvector"
                        break
                    except (httpx.HTTPError,ValueError):
                        if server.poll() is not None:
                            log.seek(0)
                            raise RuntimeError(log.read()) from None
                        time.sleep(.06)
                else:
                    log.seek(0)
                    raise RuntimeError(log.read())
                flow(url,args.chromium,args.screenshot_dir)
            except Exception:
                log.seek(0)
                print(log.read(),file=sys.stderr)
                raise
            finally:
                server.terminate()
                server.wait(timeout=15)


if __name__ == "__main__":
    main()
