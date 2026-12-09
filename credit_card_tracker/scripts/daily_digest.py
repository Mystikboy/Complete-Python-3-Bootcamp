"""Print (and optionally email) today's alerts - schedule it daily if you like.

    python scripts/daily_digest.py                # print alerts
    python scripts/daily_digest.py --email        # also email them

Email settings come from environment variables:
    TRACKER_SMTP_HOST (e.g. smtp.office365.com), TRACKER_SMTP_PORT (587),
    TRACKER_SMTP_USER, TRACKER_SMTP_PASSWORD (an app password), TRACKER_DIGEST_TO
    (comma-separated: you and your spouse).

Windows: Task Scheduler -> "python <path>\\scripts\\daily_digest.py --email".
macOS/Linux: a cron line such as  7 8 * * *  cd <path> && python scripts/daily_digest.py --email
"""

from __future__ import annotations

import argparse
import os
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker.alerts import collect_alerts  # noqa: E402
from tracker.config import build_storage, load_config  # noqa: E402
from tracker.engine import Engine  # noqa: E402
from tracker.repository import Repository  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--email", action="store_true")
    ap.add_argument("--min-level", choices=["urgent", "warning", "info"], default="warning")
    args = ap.parse_args()
    repo = Repository(build_storage(load_config()))
    eng = Engine.from_repo(repo)
    order = {"urgent": 0, "warning": 1, "info": 2}
    alerts = [a for a in collect_alerts(eng, repo.fee_events()) if order[a.level] <= order[args.min_level]]
    body = "\n\n".join(f"[{a.level.upper()}] {a.title}\n{a.detail}" for a in alerts) or "Nothing needs attention today."
    print(body)
    if args.email and alerts:
        msg = EmailMessage()
        msg["Subject"] = f"Card tracker: {len(alerts)} item(s) need attention"
        msg["From"] = os.environ["TRACKER_SMTP_USER"]
        msg["To"] = os.environ["TRACKER_DIGEST_TO"]
        msg.set_content(body)
        with smtplib.SMTP(os.environ.get("TRACKER_SMTP_HOST", "smtp.office365.com"),
                          int(os.environ.get("TRACKER_SMTP_PORT", "587"))) as s:
            s.starttls()
            s.login(os.environ["TRACKER_SMTP_USER"], os.environ["TRACKER_SMTP_PASSWORD"])
            s.send_message(msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
