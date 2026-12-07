"""Score the same fixed policy queries across retrieval methods."""
import argparse
from importlib.resources import files
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from statistics import median

from .retrieval import retrieve


def evaluate(store=None):
    cases = json.loads(files("opsworkbench.data").joinpath("evaluation.json").read_text(encoding="utf-8"))
    result = {"data":"직접 작성한 가상 규정·질의","case_count":len(cases),"modes":{}}
    for mode in ("lexical","hybrid"):
        rows = []
        for case in cases:
            started = perf_counter()
            evidence = retrieve(case["q"],case["role"],limit=3,mode=mode,vector_store=store,include_supplemental=False)
            refs = [item["ref"] for item in evidence]
            expected = case["ref"]
            rank = refs.index(expected)+1 if expected in refs else None
            rows.append(case | {"rank":rank,"returned":refs,"elapsed_ms":round((perf_counter()-started)*1000,3),
                                "abstained":not refs})
        answerable = [row for row in rows if row["ref"]]
        unanswerable = [row for row in rows if not row["ref"]]
        item = {
            "answerable":len(answerable),"unanswerable":len(unanswerable),
            "hit_at_1":sum(row["rank"] == 1 for row in answerable),
            "hit_at_3":sum(row["rank"] is not None for row in answerable),
            "mrr_at_3":round(sum(1/row["rank"] for row in answerable if row["rank"])/len(answerable),3),
            "abstained":sum(row["abstained"] for row in unanswerable),
            "median_ms":round(median(row["elapsed_ms"] for row in rows),3),
            "wrong_version_results":sum(ref.startswith("ASSET-v2/") for row in rows for ref in row["returned"]),
            "restricted_results":sum(ref.startswith("AUDIT-v1/") for row in rows
                                     if row["role"]=="staff" for ref in row["returned"]),
            "cases":rows,
        }
        result["modes"][mode] = item
    result["vector_backend"] = "pgvector" if store and store.pgvector else "Python"
    return result


def main():
    parser = argparse.ArgumentParser(description="Evaluate policy retrieval using the bundled dataset.")
    parser.add_argument("--json",type=Path)
    parser.add_argument("--postgres",action="store_true",help="Use a local pgserver PostgreSQL fixture.")
    args = parser.parse_args()
    if args.postgres:
        from scripts.postgres_fixture import postgres_fixture
        from .store import Store
        with postgres_fixture() as dsn, TemporaryDirectory() as temp:
            result = evaluate(Store(Path(temp),dsn))
    else:
        result = evaluate()
    summary = result | {"modes":{name:{k:v for k,v in values.items() if k!="cases"}
                                 for name,values in result["modes"].items()}}
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    if args.json:
        args.json.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
