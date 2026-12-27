"""Read bounded CSV files for purchase receipts."""
from collections import Counter
import csv
from io import StringIO
import re

from .domain import DomainError, ITEMS, SITES

RECEIPT_FIELDS = ("receipt_id", "request_id", "site", "sku", "quantity")


def parse_receipts(text):
    reader = csv.reader(StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    rows = []
    try:
        headers = [field.strip() for field in next(reader, [])]
        if len(headers) != len(RECEIPT_FIELDS) or set(headers) != set(RECEIPT_FIELDS):
            raise DomainError("receipt_csv_header", "CSV 첫 행에 receipt_id, request_id, site, sku, quantity가 필요합니다.", 422)
        for cells in reader:
            fields = [field.strip() for field in cells]
            if not any(fields):
                continue
            if len(rows) == 50:
                raise DomainError("receipt_csv_limit", "입고 CSV는 한 번에 50행까지 처리합니다.", 422)
            values = dict(zip(headers, fields))
            row = {field: values.get(field, "") for field in RECEIPT_FIELDS}
            row["line"] = reader.line_num
            errors = []
            if len(fields) != len(headers):
                errors.append("열 개수가 헤더와 다릅니다.")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", row["receipt_id"]):
                errors.append("입고 ID는 영문 또는 숫자로 시작하고 영문, 숫자, 점, 밑줄, 하이픈만 64자까지 사용합니다.")
            if not re.fullmatch(r"[0-9a-f]{32}", row["request_id"]):
                errors.append("구매 검토 요청의 전체 ID를 입력해 주세요.")
            if row["site"] not in SITES or row["sku"] not in ITEMS:
                errors.append("등록된 사업장 코드와 장비 코드를 입력해 주세요.")
            quantity = row["quantity"]
            if re.fullmatch(r"[1-9][0-9]{0,2}", quantity) and int(quantity) <= 100:
                row["quantity"] = int(quantity)
            else:
                errors.append("수량은 1~100 사이의 정수로 입력해 주세요.")
            row["errors"] = errors
            rows.append(row)
    except csv.Error:
        raise DomainError("receipt_csv_format", "CSV 형식을 읽을 수 없습니다. 따옴표와 쉼표를 확인해 주세요.", 422) from None
    if not rows:
        raise DomainError("receipt_csv_empty", "CSV에 입고할 행을 입력해 주세요.", 422)
    ids = Counter(row["receipt_id"] for row in rows)
    for row in rows:
        if row["receipt_id"] and ids[row["receipt_id"]] > 1:
            row["errors"].append("같은 파일에서 입고 ID가 중복됐습니다.")
    return rows
