"""Build a weekly operations report from committed request events."""
from datetime import date, datetime, time, timedelta, timezone

from .domain import DomainError, TERMINAL
from .store import Store

KST = timezone(timedelta(hours=9))


def report_week(week: date | None) -> tuple[date, date]:
    today = datetime.now(KST).date()
    current_week = today - timedelta(days=today.weekday())
    start = current_week if week is None else week
    if start == date.min or start > current_week or start.weekday() != 0:
        raise DomainError("invalid_week", "이번 주 또는 지난 주의 월요일을 선택해 주세요.", 422)
    return start, current_week


def weekly_report(store: Store, week: date | None):
    start, current_week = report_week(week)
    end = start + timedelta(days=7)

    def utc_boundary(day):
        return datetime.combine(day, time.min, KST).astimezone(timezone.utc).isoformat(timespec="microseconds")

    activity = {"received": [], "processed": [], "pending": []}
    counts_by_outcome = dict.fromkeys(sorted(TERMINAL), 0)
    for event in store.weekly_activity(utc_boundary(start), utc_boundary(end)):
        kind = event["event"]
        if kind == "submitted":
            activity["received"].append(event)
        elif kind == "pending":
            activity["pending"].append(event | {"event": "submitted"})
        else:
            activity["processed"].append(event)
            counts_by_outcome[kind] += 1
    return {
        "week_start": start,
        "week_end": end - timedelta(days=1),
        "current_week_start": current_week,
        "timezone": "Asia/Seoul",
        "counts": {group: len(events) for group, events in activity.items()},
        "outcomes": counts_by_outcome,
        "evidence": activity,
    }
