"""Calendar (.ics) export: annual fees, payment due dates, welcome-offer deadlines.

Import the file into Outlook / Google / Apple Calendar (or subscribe to it from
the shared OneDrive folder) to get phone reminders without running a server.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from .engine import Engine
from .fees import payment_dues


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def _event(uid: str, day: date, summary: str, description: str, alarms_days: list[int]) -> list[str]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}@card-tracker",
        f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
        f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{_esc(summary)}",
        f"DESCRIPTION:{_esc(description)}",
        "TRANSP:TRANSPARENT",
    ]
    for d in alarms_days:
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(summary)}",
                  f"TRIGGER:-P{d}D", "END:VALARM"]
    lines.append("END:VEVENT")
    return lines


def build_calendar(engine: Engine) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Card Tracker//EN",
             "CALSCALE:GREGORIAN", "X-WR-CALNAME:Credit cards"]
    af_lead = int(engine.settings.get("af_alert_days", 30))
    for card in engine.active_cards():
        label = engine.card_label(card.id)
        terms = engine.terms_for(card)
        fee = card.annual_fee_amount if card.annual_fee_amount is not None else terms.annual_fee
        if card.annual_fee_date and fee != 0:
            fee_txt = f"S${fee:,.2f}" if fee else "annual fee"
            lines += _event(f"{card.id}-af-{card.annual_fee_date:%Y%m%d}", card.annual_fee_date,
                            f"Annual fee: {label} ({fee_txt})",
                            "Ask the bank to waive the annual fee. Log the outcome in the tracker.",
                            [af_lead, 7])
        if card.welcome_deadline and card.welcome_min_spend:
            lines += _event(f"{card.id}-welcome-{card.welcome_deadline:%Y%m%d}", card.welcome_deadline,
                            f"Welcome-offer deadline: {label}",
                            f"Spend S${card.welcome_min_spend:,.0f} by today for: {card.welcome_reward}", [14, 3])
    for due in payment_dues(engine):
        label = engine.card_label(due.card.id)
        lines += _event(f"{due.card.id}-due-{due.due_date:%Y%m%d}", due.due_date,
                        f"Card payment due: {label}",
                        f"Statement of {due.statement_date:%d %b %Y}. Pay in full to avoid interest.", [3])
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
