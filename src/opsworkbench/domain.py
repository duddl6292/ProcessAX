"""Shared request and inventory contracts."""
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

SITES = {
    "seoul": ("서울 본사", "서울", "본사", "seoul", "hq"),
    "daejeon": ("대전 운영센터", "대전", "운영센터", "daejeon"),
}
ITEMS = {
    "MON-24": ("모니터", "디스플레이", "monitor", "mon-24"),
    "LAP-14": ("노트북", "랩탑", "laptop", "lap-14"),
    "KEY-01": ("키보드", "keyboard", "key-01"),
    "DOC-01": ("도킹스테이션", "도킹 스테이션", "독", "docking station", "doc-01"),
}
SEED_INVENTORY = (
    ("seoul", "MON-24", 12, 3), ("daejeon", "MON-24", 2, 1),
    ("seoul", "LAP-14", 5, 1), ("daejeon", "LAP-14", 1, 1),
    ("seoul", "KEY-01", 18, 4), ("daejeon", "KEY-01", 7, 1),
    ("seoul", "DOC-01", 4, 1), ("daejeon", "DOC-01", 2, 0),
)
MAX_BY_ITEM = {"LAP-14": 1, "MON-24": 3, "KEY-01": 3, "DOC-01": 3}
TERMINAL = frozenset({"reserved", "purchase_review", "rejected", "stock_conflict"})


@dataclass(frozen=True)
class Actor:
    id: str
    name: str
    role: str


ACTORS = {
    "requester": Actor("staff-demo", "한서윤", "staff"),
    "reviewer": Actor("reviewer-demo", "이도현", "reviewer"),
}


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: str | None = None
    sku: str | None = None
    quantity: int | None = Field(default=None, ge=1, le=100)
    purpose: str | None = Field(default=None, max_length=120)
    ambiguous: bool = False
