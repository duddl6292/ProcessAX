# Ops Workbench

**사내 장비 요청을 규정 근거 확인부터 재고 예약까지 처리하는 AX 포트폴리오 데모**

가상 회사 누리테크의 장비 지급 업무를 모델링했다. 직원이 장비 요청을 작성하면 시스템은 현행 규정과 가용 재고를 표시하고 제출 가능한 경로를 안내한다. 운영 승인자가 검토를 마치면 트랜잭션 안에서 수량을 재확인하고 예약을 기록한다. 가용 재고가 부족한 요청은 구매 검토에서 멈춘다.

## Windows에서 실행

ZIP을 풀고 해당 폴더에서 PowerShell을 연다. Python 3.12가 필요하다. 배포 ZIP의 wheel에 빌드한 화면이 포함되어 있다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\dist\internal_ops_workbench-0.3.0-py3-none-any.whl
.\.venv\Scripts\python.exe -m opsworkbench
```

[127.0.0.1:8765](http://127.0.0.1:8765)를 열면 가상 신청자 역할로 시작한다. 첫 설치에서 Python 의존성을 내려받는다. 기본 실행은 SQLite, 규칙 파서 및 로컬 문서 검색을 사용하므로 API 키가 필요 없다. 데이터 기본 경로는 현재 작업 폴더의 `.workbench`이다. 다른 시연은 `OPS_DATA_DIR`에 빈 폴더를 지정해서 시작할 수 있다.

## 시연 순서

1. 워크벤치에서 **신규 입사자** → **규정과 재고 확인**을 선택한다. 화면에는 서울 본사 모니터 요청 2대와 초기 가용 수량 9대가 표시된다.
2. **운영 승인자에게 제출**을 누르고 우측 상단에서 **운영 승인자** 역할로 전환한다.
3. 요청을 열고 검토 메모를 작성한 뒤 **요청 승인**을 누른다. **예약 완료**, 현재 가용 7대, 감사 이력을 확인한다.
4. **규정 문서**에서 현행/이전 버전을 비교하거나 승인자 역할로 가상 보충 Markdown을 등록한다. 같은 문서 코드에 새 버전을 등록하면 이전 버전이 검색에서 빠진다.
5. **검색 평가**에서 두 방식의 결과를 비교하고 **실패만** 필터를 눌러 실패 질의를 확인한다.
6. 운영 승인자 메뉴의 **주간보고**에서 해당 주의 접수, 검토 처리, 승인 대기를 확인한다. **후속 조치 초안 만들기**를 눌러 규정과 근거 요청을 확인한다. 조치 문장을 편집하고 보고서를 확정한 뒤 **PDF로 저장**을 눌러 브라우저 인쇄 창에서 PDF 파일로 저장한다.

운영 승인자는 **검색 평가 → 업무 판단 검증 → 검증 실행**에서 사업장 누락, 현행 지급 한도, 마지막 재고 승인, Gemini 시간 초과 재현의 기대값과 실제값을 대조할 수 있다. 검증마다 임시 SQLite에 가상 요청을 만들고, Gemini 시간 초과는 외부 호출 없이 재현한다.

### 요청 판단과 재고 변경 시연

```powershell
.\.venv\Scripts\python.exe -m opsworkbench --decision-demo
```

[8767 시연 화면](http://127.0.0.1:8767)에서 **운영 승인자**로 바꾼다. 대전 운영센터에 가용 모니터 1개가 있고, 두 팀의 요청은 각각 1개가 가용했던 때 분석을 마친 상태다. 먼저 현장 점검팀 요청을 승인하면 **예약 완료**가 된다. 이어 교육 준비팀 요청을 승인하면 **재고 변경**이 된다. 두 번째 요청 상세의 **가용 재고 확인**에서 분석 시점 1개와 승인 직전 0개를 비교한다. 적용 조항을 펼쳐 승인 시 재고를 확인하는 규정도 확인한다. 실행마다 별도의 임시 SQLite에서 두 요청을 다시 준비한다.

검토가 끝난 요청의 **검토서 PDF로 저장**을 누르면 저장된 요청·적용 규정·재고 수치·담당자 메모를 A4 인쇄 양식으로 볼 수 있다. 브라우저 인쇄 창의 대상에서 **PDF로 저장**을 선택한다.

### 입고 CSV 시연

`--weekly-demo`로 실행하고 **운영 승인자 → 요청 및 승인**에서 대전 노트북 **구매 검토 접수** 건을 연다. **입고 CSV 양식 → 입고 검수 열기**를 누르고 받은 CSV를 올린다. **CSV 미리보기**에서 확정 가능 1행을 확인하면 **입고 확정**을 누른다. 재고 현황에서 대전 노트북 가용 재고가 0개에서 1개가 되고, 해당 요청의 처리 이력에 입고 반영이 추가된다. 같은 파일을 다시 미리 보면 이미 반영된 행으로 표시된다. 가상 장비가 실제로 도착했다는 상황을 시연한다.

### 현장 점검팀 주간보고 시연

이미 설치한 저장소에서 아래를 실행하고 [8766 시연 화면](http://127.0.0.1:8766)을 연다.

```powershell
.\.venv\Scripts\python.exe -m opsworkbench --weekly-demo
```

실행할 때마다 임시 SQLite에 가상 현장 점검팀 요청 3건을 준비한다. 서울 본사 모니터는 예약 완료, 대전 운영센터 노트북은 가용 재고가 0대여서 구매 검토 접수, 대전 키보드는 승인 대기 상태다. **운영 승인자 → 주간보고**의 이번 주에서 접수 3건, 검토 처리 2건, 승인 대기 1건을 확인한다. 초안의 주제별 근거 요청과 규정 원문을 열어 본 뒤 확정하고 PDF로 저장한다. 시연 데이터는 서버를 종료하면 정리되므로 PDF는 종료 전에 저장한다. 일반 실행은 `.workbench` 또는 지정한 운영 데이터 경로를 사용한다.

## 주간보고

팀장이 운영 업무량과 후속 조치를 확인할 때 사용한다. 보고서는 애플리케이션 DB의 승인 감사 이력을 읽고 한국시간 월요일 0시부터 다음 월요일 0시 직전까지 집계한다. 금요일 접수 후 다음 주 월요일에 승인하면 지난주 접수와 이번 주 검토 처리에 각각 1건으로 표시된다. 승인 대기는 해당 주의 집계 종료 시점까지 검토 결과가 없는 요청이다. 이번 주 수치는 조회 시점에 기록된 이벤트로 계산한다.

검토 처리는 예약 완료, 구매 검토 접수, 반려, 재고 변경을 포함한다. 후속 조치 초안은 감사 이벤트의 상태와 현행 규정 조항을 연결한다. Gemini를 켜면 조치 문장을 생성하며, 기본 실행이나 모델 오류 시에는 규칙 기반 문장을 제공한다. Markdown에는 집계 수치와 후속 조치, 규정과 요청의 근거가 포함된다. 이전 버전과 같은 폴더에서 실행하면 기존 SQLite 감사 이력도 조회할 수 있다. [주간보고 설계](docs/weekly_report.md)

확정 시 초안 기준의 수치와 근거, 수정된 조치와 검토 메모, 운영 승인자와 확정 시각을 저장한다. 확정본은 같은 기간에 추가로 기록된 업무와 관계없이 당시 수치로 다시 열 수 있다. A4 인쇄 양식에는 접힌 규정과 집계 근거까지 펼쳐 표시된다. PDF 저장 대상과 파일 위치는 브라우저 인쇄 창에서 선택한다.

선택 사항인 [n8n 확정 알림](docs/weekly_webhook.md)을 연결하면 주간보고를 확정할 때 보고서 식별자와 집계 수치를 보내고, 화면에서 전달 결과를 확인할 수 있다.

두 데모 역할은 실제 인증을 시뮬레이션한다. 합성 자료와 시연 전용 루프백 환경에서 사용한다.

## 개발 환경

```bash
npm --prefix frontend ci
npm --prefix frontend run build
python -m pip install -e '.[test,dev]'
python -m opsworkbench
python -m pytest -q
python -m opsworkbench.evaluate --postgres
```

SQLite는 즉시 실습할 수 있는 기본 실행 환경이다. PostgreSQL과 pgvector는 `OPS_DATABASE_URL`로 연결하거나 아래 설정으로 시작한다.

```bash
docker compose up --build
```

Compose는 PostgreSQL을 내부 네트워크에 두고 웹만 컴퓨터의 127.0.0.1에 바인딩한다. 개발 시에는 임시 PostgreSQL/pgvector 서버에서 API·동시 처리·체크포인트를 검증했다. GitHub Actions는 빌드와 테스트를 실행한다. Linux의 `.[dev]`에 포함된 pgserver는 테스트용 임시 서버를 제공한다.

## Gemini 단계 실행

가상 데이터로 시연한다. 현재 작업 폴더의 `.env`에 API 키를 한 번 저장하면 다음 실행에서도 읽는다. Git과 Docker 빌드에서 `.env`를 제외하며, PowerShell 환경 변수와 같은 설정이 있으면 환경 변수가 우선한다. 공식 무료 티어에서 현재 사용할 수 있는 모델을 확인한다.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[gemini]"
if (-not (Test-Path -LiteralPath '.env')) { Copy-Item .env.example .env }
notepad .env
```

`.env`를 다음처럼 편집하고 마지막 값에는 본인의 키를 넣어 저장한다.

```dotenv
OPS_ENABLE_GEMINI=1
OPS_GEMINI_MODEL=gemini-3.5-flash-lite
GOOGLE_API_KEY=YOUR_API_KEY
```

```powershell
.\.venv\Scripts\python.exe -m opsworkbench
```

Gemini는 요청 항목 구조화, 가상 예시 규정 요약, 주간보고 후속 조치에 사용한다. 주간보고 버튼을 눌렀을 때는 집계에서 확인한 상태 분류와 배포본의 가상 규정 발췌만 전송한다. 장비 요청 분석 기능을 시연할 때는 입력 질문도 외부 API에 전달될 수 있으므로 가상 질의를 사용한다. 재고나 지급 여부는 검증한 질의와 코드 규칙으로 표시한다. 구조화 응답, 실패 시 대체, 잘못된 출처 거절을 Mock으로 검증했다. 실제 계정의 API 호출은 Windows 실습에서 확인한다.

## 구조

```mermaid
flowchart TD
    A["React 신청 화면"] --> B["FastAPI 요청 API"]
    B --> C["LangGraph 요청 분석"]
    C --> D["현행 규정 검색"]
    C --> E["읽기 전용 재고 도구"]
    D --> F["정책 판단 및 초안"]
    E --> F
    F --> G["담당자 승인 대기"]
    G --> H["체크포인트 재개"]
    H --> I["트랜잭션과 감사 이력"]
```

- [기술 설계와 API](docs/architecture.md)
- [평가 및 검증 범위](docs/verification.md)
- [32개 질의의 실제 평가 원본](docs/retrieval-results.json)
- [FastAPI OpenAPI](http://127.0.0.1:8765/docs)

## 참고 문서

- [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [LangChain Gemini integration](https://docs.langchain.com/oss/python/integrations/chat/google_generative_ai)
- [Google Gemini API terms](https://ai.google.dev/gemini-api/terms)
- [PostgreSQL explicit locking](https://www.postgresql.org/docs/current/explicit-locking.html)
