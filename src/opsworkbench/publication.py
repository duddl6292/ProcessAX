"""Publish fictional supplemental Markdown into a local searchable index."""
import re

from pydantic import BaseModel, ConfigDict, Field

from .domain import DomainError
from .store import now


class DocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{1,23}$")
    title: str = Field(min_length=2,max_length=70)
    version: str = Field(pattern=r"^[0-9]{1,4}(\.[0-9]{1,4}){0,2}$")
    visibility: str = Field(pattern=r"^(staff|reviewer)$")
    markdown: str = Field(min_length=20,max_length=5000)


def build_document(payload):
    chunks = re.split(r"(?m)^#{1,4}\s+", payload.markdown, maxsplit=21)
    if len(chunks)>21:
        raise DomainError("too_many_sections","문서 제목은 최대 20개까지 지원합니다.",422)
    parts = []
    for index, chunk in enumerate(chunks):
        if not chunk.strip():
            continue
        if index>0 and "\n" in chunk:
            label,body = chunk.split("\n",1)
        else:
            label,body = "본문",chunk
        clean = body.strip()
        if not clean:
            continue
        # Fixed-size passages keep evidence compact and retrieval granularity bounded.
        for offset in range(0,len(clean),600):
            excerpt = clean[max(0,offset-50):offset+600]
            parts.append({"id":f"p{len(parts)+1}","title":label.strip()[:90],
                          "body":excerpt,"tags":""})
    if not parts:
        raise DomainError("document_empty","검색할 수 있는 문서 본문이 필요합니다.",422)
    family = "SUP-"+payload.code
    return {"id":f"{family}-v{payload.version}","family":family,"title":payload.title,
            "version":payload.version,"current":True,"visibility":payload.visibility,"effective":now()[:10],
            "abstract":parts[0]["body"][:110],"sections":parts,"supplemental":True}
