"""Create a fictional field inspection scenario through the normal workflow."""
from contextlib import closing
from uuid import uuid4

from .domain import ACTORS
from .model import Model
from .workflow import Workflows


def seed_weekly_demo(store):
    requester = ACTORS["requester"]
    reviewer = ACTORS["reviewer"]
    cases = (
        ("서울 본사 현장 점검팀 작업용 모니터 2대를 신청합니다.",
         "현장 점검팀의 업무 장비와 서울 본사 가용 수량을 확인했습니다."),
        ("대전 운영센터 현장 점검 기록에 사용할 노트북 1대를 신청합니다.",
         "가용 재고가 없어 구매 검토를 접수했습니다. 견적과 비용 코드를 확인해 주세요."),
        ("대전 운영센터 현장 점검팀 복귀 후 사용할 키보드 1대를 신청합니다.", None),
    )

    with closing(Workflows(store, Model())) as workflows:
        for question, note in cases:
            draft = store.draft(requester, uuid4().hex, question, question,
                                lambda: workflows.analyze(question, {}, requester))
            request_id = draft["id"]
            workflows.submit(request_id, requester)
            if note is not None:
                workflows.review(request_id, reviewer, True, note)
