#!/usr/bin/env python3
"""8ET read-only public availability watchdog. No betting, no publishing, no data edits."""
import concurrent.futures
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://8et.ru"
USER_AGENT = "8ET-Availability-Watchdog/1.0 (+https://github.com/koshkakoshka1/8et-feed)"
ISSUE_TITLE = "[8ET WATCHDOG] Public website or feed unavailable"
UTC = dt.timezone.utc

CHECKS = [
    ("homepage", "/", "html", "Прогнозы на спорт"),
    ("statistics", "/statistics", "html", "Статистика прогнозов"),
    ("results", "/results", "html", "Результаты прогнозов"),
    ("robots", "/robots.txt", "text", "User-agent:"),
    ("sitemap", "/sitemap.xml", "text", "<sitemap"),
    ("paged_feed", "/api/site-feed?paged=1", "paged", None),
    ("feed_summary", "/api/site-feed?mode=summary", "summary", None),
    ("feed_health", "/api/feed-health", "health", None),
]

def request(url, timeout=16, attempts=2, headers=None, method=None, payload=None):
    if headers is None:
        headers = {}
    hdr = {"Accept": "text/html,application/json,text/plain,application/xml", "Accept-Encoding": "identity", "User-Agent": USER_AGENT}
    hdr.update(headers)
    last = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, data=payload, headers=hdr, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as response:
                data = response.read(180_000)
                return response.status, response.geturl(), response.headers.get("content-type", ""), data.decode("utf-8", errors="replace")
        except Exception as exc:
            last = exc
            if attempt + 1 < attempts:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{type(last).__name__}: {str(last)[:180]}")

def check(item):
    name, path, kind, expected = item
    begin = time.monotonic()
    try:
        status, final_url, content_type, body = request(BASE + path)
        if status != 200:
            raise ValueError(f"HTTP {status}")
        if urllib.parse.urlparse(final_url).hostname not in ("8et.ru", "www.8et.ru"):
            raise ValueError("unexpected redirect host")
        if kind == "html":
            if "text/html" not in content_type or expected not in body or "viewport" not in body:
                raise ValueError("HTML page lacks its required content or mobile viewport")
            if name == "results" and "/api/site-feed?paged=1" not in body:
                raise ValueError("results page reverted to heavy non-paged feed")
        elif kind == "text":
            if expected not in body:
                raise ValueError("required public text missing")
        elif kind == "paged":
            if "application/json" not in content_type:
                raise ValueError("feed is not JSON")
            feed = json.loads(body)
            rows = feed.get("rows")
            if not isinstance(rows, list) or len(rows) > 24 or feed.get("pageSize") != 24:
                raise ValueError("invalid feed pagination (expected first 24)")
            if feed.get("live") is not True:
                raise ValueError("feed does not indicate live source")
            if rows and (not isinstance(rows[0], dict) or not rows[0].get("id")):
                raise ValueError("feed first card lacks ID")
            asof = dt.datetime.fromisoformat(str(feed.get("asOf", "")).replace("Z", "+00:00"))
            seconds = (dt.datetime.now(UTC) - asof).total_seconds()
            if seconds < -300 or seconds > 900:
                raise ValueError(f"feed snapshot stale by {int(seconds)}s")
            return {"name": name, "ok": True, "seconds": round(time.monotonic()-begin, 2),
                    "details": f"cards={len(rows)}, asOf={feed.get('asOf')}, source={str(feed.get('source'))[:40]}"}
        elif kind == "summary":
            summary = json.loads(body)
            if summary.get("live") is not True or not isinstance(summary.get("summary"), dict):
                raise ValueError("summary API is not live or has no totals")
            totals = summary["summary"]
            if not all(isinstance(totals.get(x), (int, float)) and totals[x] >= 0 for x in ("total", "wins", "losses", "pending")):
                raise ValueError("summary has invalid totals")
            if totals["wins"] + totals["losses"] + totals["pending"] > totals["total"]:
                raise ValueError("inconsistent summary counts")
        elif kind == "health":
            health = json.loads(body)
            if health.get("configured") is not True or health.get("needsExecUrl") is True or health.get("secretExposed") is True:
                raise ValueError("feed configuration is unhealthy")
        return {"name": name, "ok": True, "seconds": round(time.monotonic()-begin, 2)}
    except Exception as exc:
        return {"name": name, "ok": False, "seconds": round(time.monotonic()-begin, 2),
                "error": f"{type(exc).__name__}: {str(exc)[:240]}"}

def gh_api(path, method="GET", body=None):
    token = os.environ.get("GH_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not token or repo != "koshkakoshka1/8et-feed":
        return None
    headers = {"Accept": "application/vnd.github+json", "Authorization": "Bearer " + token,
               "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"}
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    try:
        _, _, _, raw = request(f"https://api.github.com/repos/{repo}{path}",
                              timeout=15, attempts=1, headers=headers, method=method, payload=payload)
        return json.loads(raw) if raw else {}
    except Exception as exc:
        print("GITHUB_ALERT_ERROR", type(exc).__name__, str(exc)[:200], flush=True)
        return None

def alert(failures, report):
    found = gh_api("/issues?state=open&per_page=100")
    incidents = [row for row in (found or []) if row.get("title") == ISSUE_TITLE and "pull_request" not in row]
    issue = incidents[0] if incidents else None
    if failures:
        if issue:
            print("INCIDENT_ALREADY_OPEN", issue.get("html_url", ""), flush=True)
            return
        text = ("Automated public 8ET check failed. Site availability may vary by network. "
                "Do not blindly redeploy or modify historical betting records.\n\n"
                "UTC: " + dt.datetime.now(UTC).isoformat() +
                "\n\nFailing checks:\n" +
                "\n".join(f"- {row['name']}: {row.get('error', '')}" for row in failures) +
                "\n\nOther checks:\n" +
                "\n".join(f"- {row['name']}: {'OK' if row['ok'] else 'FAIL'}, {row['seconds']}s" for row in report) +
                "\n\nRun: https://github.com/koshkakoshka1/8et-feed/actions/workflows/8et-watchdog.yml")
        posted = gh_api("/issues", method="POST", body={"title": ISSUE_TITLE, "body": text})
        if posted:
            print("INCIDENT_CREATED", posted.get("html_url", ""), flush=True)
    elif issue:
        number = issue["number"]
        gh_api(f"/issues/{number}/comments", method="POST",
               body={"body": "All public HTTP/JSON checks passed again at " + dt.datetime.now(UTC).isoformat() +
                       ". Previous incident closed automatically; check Apps Script and result processing separately."})
        updated = gh_api(f"/issues/{number}", method="PATCH", body={"state": "closed"})
        if updated:
            print("INCIDENT_RESOLVED", updated.get("html_url", ""), flush=True)

def main():
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        report = list(pool.map(check, CHECKS))
    failures = [r for r in report if not r["ok"]]
    result = {"checkedAtUTC": dt.datetime.now(UTC).isoformat(), "base": BASE,
              "checks": report, "failedCount": len(failures)}
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        try:
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
                file.write("## 8ET availability watchdog\n\n")
                for row in report:
                    file.write(f"- {'✅' if row['ok'] else '❌'} {row['name']}: {row['seconds']}s {row.get('details', row.get('error', ''))}\n")
        except OSError:
            pass
    alert(failures, report)
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
