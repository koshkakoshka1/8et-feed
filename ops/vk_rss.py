"""Forward approved 8ET SEO queue rows to the VK-only RSS feed. No VK API calls."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo
import argparse
import hashlib
import json
import re

MSK = ZoneInfo("Europe/Moscow")
UTC = timezone.utc
SLOTS = (9, 15, 20)
ROUTES = {"telegram:@ru8etru", "max", "vk", "facebook", "threads"}
FOOTER = "Актуальные прогнозы на 8et.ru"
NOTICE = "Это редакционный разбор, а не опубликованный прогноз на конкретный исход."
SOURCES = ("khl.ru nhl.com nba.com premierleague.com laliga.com legaseriea.it "
           "bundesliga.com ligue1.com uefa.com fifa.com ufc.com atptour.com "
           "wtatennis.com euroleaguebasketball.net euroleaguebasketball.com "
           "vhlru.ru shl.se liiga.fi hokej.cz del.org sihf.ch").split()
QUEUE = Path("social-editorial-queue.json")
FEED = Path("vk-social-rss.xml")


class Invalid(ValueError):
    pass


def require(test, reason):
    if not test:
        raise Invalid(reason)


def moscow(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(dt.tzinfo is not None, "timezone_required")
    return dt.astimezone(MSK)


def official(url):
    if not isinstance(url, str) or len(url) > 500 or not url.startswith("https://"):
        return False
    parsed = urlsplit(url)
    host = parsed.netloc.lower()
    return (re.fullmatch(r"[a-z0-9.-]+", host) is not None and parsed.path.startswith("/")
            and any(host == d or host.endswith("." + d) for d in SOURCES))


def active_slot(now):
    """Bucket a delayed run and its publication timestamp into the same MSK slot."""
    for hour in SLOTS:
        scheduled = now.replace(hour=hour, minute=44, second=0, microsecond=0)
        if scheduled <= now < scheduled + timedelta(hours=1):
            return hour
    return None


def select(doc, now):
    target = active_slot(now)
    if target is None:
        return None, "outside_slot"
    require(doc.get("version") == 1, "wrong_queue_version")
    require(set(doc) == {"version", "day", "items"} and 1 <= len(doc["items"]) <= 3,
            "invalid_document")
    if doc.get("day") != now.date().isoformat():
        return None, "queue_not_today"
    slots, events, matches = set(), set(), set()
    selected = None
    for batch in doc["items"]:
        require(set(batch) == {"slot", "rows", "missing_routes"}, "invalid_batch")
        slot = batch["slot"]
        require(slot in SLOTS and slot not in slots, "bad_slot")
        slots.add(slot)
        rows = batch["rows"]
        routes = [r["route"] for r in rows] + batch["missing_routes"]
        require(len(routes) == len(ROUTES) and set(routes) == ROUTES, "ambiguous_routes")
        for r in rows:
            start = moscow(r["event_at"])
            teams = sorted(re.sub(r"[^a-zа-яё0-9]", "", t.lower())
                           for t in re.split(r"\s+(?:[—–-]|vs?\.?)\s+", r["match"], flags=re.I))
            identity = (r["league"], start, tuple(teams))
            key = (r["key"], r["id"])
            require(key not in events and identity not in matches, "duplicate_fixture")
            events.add(key)
            matches.add(identity)
            if slot == target and r["route"] == "vk":
                selected = r
    return (selected, "ready") if selected else (None, "no_vk_row")


def sentence(text, maximum):
    if len(text) <= maximum:
        return text
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for part in parts:
        new = (out + " " + part).strip()
        if len(new) > maximum:
            break
        out = new
    return out


def render(row, now):
    require(set(row) == {"route", "id", "key", "status", "sport", "league", "match", "event_at",
                         "verified_at", "sources", "text"} and row["route"] == "vk", "unexpected_fields")
    require(row["sport"] in {"football", "basketball", "hockey", "tennis", "combat", "other"}
            and 2 <= len(row["league"]) <= 100 and 2 <= len(row["match"]) <= 200,
            "invalid_match")
    start, checked = moscow(row["event_at"]), moscow(row["verified_at"])
    # The queue day is the publication date. A night game can cross midnight.
    next_morning = (now + timedelta(days=1)).replace(hour=SLOTS[0], minute=0, second=0, microsecond=0)
    require(row["status"] == "UPCOMING" and start < next_morning
            and timedelta(minutes=25) <= start - now <= timedelta(days=1), "not_upcoming")
    require(timedelta(0) <= now - checked <= timedelta(minutes=150), "stale_verification")
    require(re.fullmatch(r"[a-z0-9_-]{2,80}", row["id"])
            and re.fullmatch(r"[a-z0-9_-]{2,30}", row["key"]), "invalid_event_id")
    require(isinstance(row["sources"], list) and 1 <= len(row["sources"]) <= 4 and all(map(official, row["sources"])), "source_rejected")
    text = row["text"]
    parts = text.split("\n\n")
    require(800 <= len(text) <= 3500 and len(parts) >= 6 and parts[-2:] == [NOTICE, FOOTER]
            and text.count(FOOTER) == 1 and parts[0].startswith("Бесплатные прогнозы на ")
            and re.search(r"[—–:]", parts[0]) and 25 <= len(parts[0]) <= 140 and "\n" not in parts[0]
            and parts[1] == start.strftime("Начало: %d.%m в %H:%M МСК."), "invalid_copy")
    require(not re.search(r"https?:|www\.|[<>\x00-\x09\x0b-\x1f]|гарантированн|безрисков|"
                          r"100\s*%|guaranteed|risk.free|(?:[\w-]+\.)+(?:ru|com|net|org|рф|io|me|pro|site)\b",
                          text[:-len(FOOTER)], re.I), "invalid_body")
    # Same short format as vkCompactText2812_ in the SEO editor.
    fact = sentence(parts[3], 240) or sentence(parts[2], 200)
    angle = sentence(parts[4], 230) or sentence(parts[1], 200)
    require(fact and angle and fact != angle and angle not in {NOTICE, parts[1]}, "weak_copy")
    message = "\n\n".join([*parts[:2], fact, angle, NOTICE, FOOTER])
    if len(message) > 900:
        message = "\n\n".join([*parts[:2], fact, NOTICE, FOOTER])
    require(250 <= len(message) <= 900, "length_rejected")
    return parts[0], message


def stage(doc, prior, now):
    now = now.astimezone(MSK)
    require(len(prior) < 900_000 and b"<!DOCTYPE" not in prior.upper(), "unsafe_feed")
    root = ET.fromstring(prior)
    channel = root.find("channel")
    require(root.tag == "rss" and root.get("version") == "2.0"
            and len(root.findall("channel")) == 1 and channel.findtext("link") == "https://8et.ru/"
            and channel.findtext("title") == "8ET — Бесплатные прогнозы на спорт", "wrong_feed")
    row, status = select(doc, now)
    if row is None:
        return prior, status
    title, message = render(row, now)
    key = row["key"] + "|" + row["id"]
    guid = "8et-vk-" + hashlib.sha256(key.encode()).hexdigest()[:32]
    items = channel.findall("item")
    today = 0
    for old in items:
        stamp = parsedate_to_datetime(old.findtext("pubDate"))
        require(stamp.tzinfo and stamp <= now, "bad_pubdate")
        stamp = stamp.astimezone(MSK)
        if old.findtext("guid") == guid or old.findtext("description") == message:
            return prior, "already_in_feed"
        if stamp.date() == now.date():
            today += 1
            if active_slot(stamp) == active_slot(now) or old.findtext("title") == title:
                return prior, "slot_used"
    if today >= 3:
        return prior, "daily_limit"
    stamp = format_datetime(now.astimezone(UTC), usegmt=True)
    date = channel.find("lastBuildDate")
    if date is None:
        date = ET.Element("lastBuildDate")
        channel.insert(len(channel) - len(items), date)
    date.text = stamp
    item = ET.Element("item")
    ET.SubElement(item, "title").text = title
    ET.SubElement(item, "link").text = "https://8et.ru/#" + guid
    ET.SubElement(item, "guid", isPermaLink="false").text = guid
    ET.SubElement(item, "pubDate").text = stamp
    ET.SubElement(item, "description").text = message
    channel.insert(len(channel) - len(items), item)
    for old in items[29:]:
        channel.remove(old)
    ET.indent(root, space="  ")
    after = ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"
    check = ET.fromstring(after).find("channel")
    require(check.findtext("item/description") == message
            and check.findtext("item/guid") == guid
            and len(check.findall("item")) == min(30, len(items)+1), "failed_readback")
    return after, "rss_ready_wall_unverified"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    require(not FEED.is_symlink() and not QUEUE.is_symlink(), "invalid_file")
    require(QUEUE.stat().st_size <= 98304, "oversize_queue")
    original = FEED.read_bytes()
    result, status = stage(json.loads(QUEUE.read_bytes()), original, datetime.now(UTC))
    if args.write and result != original:
        FEED.write_bytes(result)
        require(FEED.read_bytes() == result, "write_mismatch")
    print(status, ("rss_changed" if result != original else "unchanged") if args.write else "dry_run")
    if args.write and status in {"queue_not_today", "no_vk_row"}:
        print("::warning::8ET SEO has no current VK row. The RSS feed has not changed.")
