"""
ics_utils.py — minimal RFC 5545 (iCalendar) writer.

Why hand-rolled instead of a library: keeps the app dependency-free
(pure stdlib) and the format needed here — a handful of VEVENTs with
optional all-day dates — is small enough to implement directly and
correctly.

This powers "calendar sync" for v1: every event and the full itinerary
can be exported as a .ics file, which iOS/Google/Outlook calendars all
import natively (Settings > Add Account > or just opening the file).
True two-way / automatic sync would need each provider's OAuth API —
noted as a v2 roadmap item in the README.
"""

import datetime
import uuid

APP_PRODID = "-//Trip Planner//Collaborative Trip Planning//EN"


def _fold(line: str) -> str:
    """RFC 5545 line folding at 75 octets, continuation lines start with a space."""
    if len(line.encode("utf-8")) <= 75:
        return line
    out = []
    while len(line.encode("utf-8")) > 75:
        # naive split on 75 chars is fine for our ASCII-heavy content
        out.append(line[:74])
        line = " " + line[74:]
    out.append(line)
    return "\r\n".join(out)


def _escape(text: str) -> str:
    if not text:
        return ""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _fmt_dt(iso_str: str) -> str:
    """'YYYY-MM-DDTHH:MM' -> '20260315T093000' (floating local time)."""
    dt = datetime.datetime.fromisoformat(iso_str)
    return dt.strftime("%Y%m%dT%H%M%S")


def _fmt_date(iso_str: str) -> str:
    dt = datetime.datetime.fromisoformat(iso_str)
    return dt.strftime("%Y%m%d")


def event_to_vevent(event: dict) -> str:
    """Build one VEVENT block from an events-table row (dict)."""
    lines = ["BEGIN:VEVENT"]
    lines.append(f"UID:{event.get('id') or uuid.uuid4()}@tripplanner")
    lines.append(f"DTSTAMP:{datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')}")

    if event.get("all_day"):
        start_date = _fmt_date(event["start_dt"])
        lines.append(f"DTSTART;VALUE=DATE:{start_date}")
        end_source = event.get("end_dt") or event["start_dt"]
        end_dt = datetime.datetime.fromisoformat(end_source) + datetime.timedelta(days=1)
        lines.append(f"DTEND;VALUE=DATE:{end_dt.strftime('%Y%m%d')}")
    else:
        lines.append(f"DTSTART:{_fmt_dt(event['start_dt'])}")
        if event.get("end_dt"):
            lines.append(f"DTEND:{_fmt_dt(event['end_dt'])}")
        else:
            # default to a 1-hour block if no end time was given
            start = datetime.datetime.fromisoformat(event["start_dt"])
            lines.append(f"DTEND:{(start + datetime.timedelta(hours=1)).strftime('%Y%m%dT%H%M%S')}")

    lines.append(_fold(f"SUMMARY:{_escape(event['title'])}"))
    if event.get("location"):
        lines.append(_fold(f"LOCATION:{_escape(event['location'])}"))
    if event.get("notes"):
        lines.append(_fold(f"DESCRIPTION:{_escape(event['notes'])}"))
    lines.append("END:VEVENT")
    return "\r\n".join(lines)


def build_ics(events: list, calendar_name: str = "Trip Itinerary") -> str:
    """Wrap one or more events in a VCALENDAR document, ready to write to a file."""
    header = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{APP_PRODID}",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{_escape(calendar_name)}",
    ]
    body = [event_to_vevent(e) for e in events]
    footer = ["END:VCALENDAR"]
    return "\r\n".join(header + body + footer) + "\r\n"


def google_calendar_link(event: dict) -> str:
    """Best-effort 'Add to Google Calendar' deep link for a single event."""
    import urllib.parse

    if event.get("all_day"):
        start = _fmt_date(event["start_dt"])
        end_source = event.get("end_dt") or event["start_dt"]
        end_dt = datetime.datetime.fromisoformat(end_source) + datetime.timedelta(days=1)
        dates = f"{start}/{end_dt.strftime('%Y%m%d')}"
    else:
        start = _fmt_dt(event["start_dt"])
        if event.get("end_dt"):
            end = _fmt_dt(event["end_dt"])
        else:
            s = datetime.datetime.fromisoformat(event["start_dt"])
            end = (s + datetime.timedelta(hours=1)).strftime("%Y%m%dT%H%M%S")
        dates = f"{start}/{end}"

    params = {
        "action": "TEMPLATE",
        "text": event["title"],
        "dates": dates,
        "details": event.get("notes") or "",
        "location": event.get("location") or "",
    }
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(params)
