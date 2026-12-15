"""Deliver the aggregate for a finalized weekly report to a configured webhook."""
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .store import json_value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_weekly_webhook(url, token, report):
    try:
        destination = urlsplit(url)
        local_http = destination.scheme == "http" and destination.hostname in {"127.0.0.1", "localhost", "::1"}
        if (not destination.hostname or destination.username is not None or destination.fragment
                or not (local_http or destination.scheme == "https")):
            return "invalid_url", None

        report_id = report["review"]["draft_id"]
        event_id = f"weekly_report.finalized:{report_id}"
        body = {
            "event": "weekly_report.finalized",
            "event_id": event_id,
            "report_id": report_id,
            "week_start": report["week_start"],
            "week_end": report["week_end"],
            "counts": report["counts"],
        }
        headers = {"Content-Type": "application/json", "Idempotency-Key": event_id}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(url, data=json_value(body).encode("utf-8"), headers=headers, method="POST")
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=5) as response:
            return None, response.status
    except HTTPError as error:
        with error:
            return "http_error", error.code
    except URLError as error:
        return "timeout" if isinstance(error.reason, TimeoutError) else "connection_error", None
    except TimeoutError:
        return "timeout", None
    except (OSError, HTTPException):
        return "connection_error", None
    except ValueError:
        return "invalid_url", None
