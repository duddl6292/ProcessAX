"""Version-aware policy retrieval with an optional pgvector ranking backend."""
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from importlib.resources import files
import hashlib
import json
import math
import re

TOKEN = re.compile(r"[\w-]+", re.UNICODE)
WIDTH = 256
STOP = {"에서","으로","있는","있어","있나요","보여줘","어떻게","되는","싶어","수","있나요","좀"}


@dataclass(frozen=True)
class Section:
    ref: str
    doc_id: str
    family: str
    document: str
    version: str
    effective: str
    current: bool
    visibility: str
    heading: str
    excerpt: str
    tags: str
    supplemental: bool = False

    def public(self):
        data = asdict(self)
        data.pop("tags")
        return data

    def text(self):
        return f"{self.document} {self.heading} {self.tags} {self.excerpt}"


def section_records(entries):
    sections = []
    for entry in entries:
        for part in entry["sections"]:
            sections.append(Section(f'{entry["id"]}/{part["id"]}',entry["id"],entry["family"],
                                    entry["title"],entry["version"],entry["effective"],entry["current"],
                                    entry["visibility"],part["title"],part["body"],part["tags"],entry.get("supplemental",False)))
    return tuple(sections)


@lru_cache(maxsize=1)
def corpus():
    entries = json.loads(files("opsworkbench.data").joinpath("policies.json").read_text(encoding="utf-8"))
    return tuple(entries),section_records(entries)


def tokens(value):
    return [word.casefold() for word in TOKEN.findall(value) if word not in STOP and len(word) > 1]


@lru_cache(maxsize=256)
def embedding(value):
    """Deterministic character n-gram feature hashing. No pretrained model."""
    weights = [0.0] * WIDTH
    for word in tokens(value):
        wrapped = "^" + word + "$"
        for size in (2, 3):
            for offset in range(len(wrapped)-size+1):
                gram = wrapped[offset:offset+size].encode("utf-8")
                digest = hashlib.blake2b(gram,digest_size=4).digest()
                bucket = int.from_bytes(digest,"big") % WIDTH
                weights[bucket] += 1.0 if digest[0] % 2 else -1.0
    norm = math.sqrt(sum(value * value for value in weights))
    return tuple(value/norm if norm else 0.0 for value in weights)


def bm25(question, sections):
    query = set(tokens(question))
    bag = [Counter(tokens(section.text())) for section in sections]
    if not bag:
        return {}
    average = sum(sum(row.values()) for row in bag) / len(bag)
    idfs = {}
    for token in query:
        frequency = sum(token in row for row in bag)
        idfs[token] = math.log1p((len(bag)-frequency+.5)/(frequency+.5))
    output = {}
    for section, counts in zip(sections,bag):
        size = sum(counts.values())
        normalizer = 1.2*(.25+.75*size/average)
        score = sum(idfs[token]*counts[token]*2.2/(counts[token]+normalizer)
                    for token in query if counts[token])
        output[section.ref] = score
    return output


def access(section, role):
    return section.visibility == "staff" or role == "reviewer"


def content(store):
    data, sections = corpus()
    if store:
        supplements = store.supplemental_documents()
        return (*data,*supplements),(*sections,*section_records(supplements))
    return data,sections


def documents(role, store=None):
    data, sections = content(store)
    return [{key:value for key,value in doc.items() if key != "sections"} | {
        "sections":[part.public() for part in sections if part.doc_id == doc["id"]]
    } for doc in data if doc["visibility"] == "staff" or role == "reviewer"]


def retrieve(question, role="staff", *, limit=4, mode="hybrid", vector_store=None, include_supplemental=True):
    sections = content(vector_store)[1] if include_supplemental else corpus()[1]
    candidates = [section for section in sections if section.current and access(section,role)]
    query = embedding(question)
    lexical = bm25(question,candidates)
    dense = None
    if mode == "hybrid" and vector_store:
        dense = vector_store.vector_scores(query,[section.ref for section in candidates])
    if dense is None:
        dense = {
            section.ref: sum(a*b for a,b in zip(query,embedding(section.text())))
            for section in candidates
        }
    lex_order = {ref:position for position,(ref,score) in
                 enumerate(sorted(lexical.items(), key=lambda entry:(-entry[1],entry[0])),1) if score > 0}
    dense_order = {ref:position for position,(ref,score) in
                   enumerate(sorted(dense.items(), key=lambda entry:(-entry[1],entry[0])),1) if score >= .19}
    ranked = []
    for section in candidates:
        ref = section.ref
        if ref not in lex_order and (mode != "hybrid" or ref not in dense_order):
            continue
        # Relative rank fusion avoids comparing BM25 and cosine score scales.
        score = 1/(10+lex_order[ref]) if ref in lex_order else 0
        if mode == "hybrid" and ref in dense_order:
            score += .8/(10+dense_order[ref])
        ranked.append((score,section))
    ranked.sort(key=lambda pair:(-pair[0],pair[1].ref))
    return [section.public() | {"score":round(score,4)} for score,section in ranked[:limit]]


def canonical(reference):
    return next(section.public() for section in corpus()[1] if section.ref == reference and section.current)
