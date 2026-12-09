"""Import transactions from a bank statement / app CSV export."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

import pandas as pd

from .mcc_lookup import lookup, normalise_merchant
from .models import MerchantMapping, Transaction


def parse_amount(value) -> float | None:
    """'1,234.50' -> 1234.5; '(12.00)' / '12.00 CR' / '-12' -> -12.0 (refund/credit)."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    s = str(value).strip()
    if not s:
        return None
    negative = s.startswith("(") and s.endswith(")") or s.upper().endswith("CR") or s.startswith("-")
    s = re.sub(r"(?i)cr$|dr$|[^\d.]", "", s)
    if not s:
        return None
    amt = float(s)
    return -amt if negative else amt


@dataclass
class ImportPreview:
    rows: list[Transaction]
    duplicates: int
    skipped: int


def read_table(data: bytes) -> pd.DataFrame:
    text = data.decode("utf-8-sig", errors="replace")
    return pd.read_csv(io.StringIO(text), sep=None, engine="python", dtype=str)


def build_transactions(
    df: pd.DataFrame,
    card_id: str,
    date_col: str,
    merchant_col: str,
    amount_col: str,
    posted_col: str | None = None,
    mcc_col: str | None = None,
    spent_by: str = "",
    charges_positive: bool = True,
    dayfirst: bool = True,
    existing: list[Transaction] | None = None,
    mappings: list[MerchantMapping] | None = None,
) -> ImportPreview:
    seen = {
        (t.card_id, t.txn_date, round(t.amount, 2), normalise_merchant(t.merchant))
        for t in (existing or [])
    }
    rows, dupes, skipped = [], 0, 0
    for _, r in df.iterrows():
        amount = parse_amount(r.get(amount_col))
        when = pd.to_datetime(r.get(date_col), dayfirst=dayfirst, errors="coerce")
        merchant = str(r.get(merchant_col) or "").strip()
        if amount is None or pd.isna(when) or not merchant:
            skipped += 1
            continue
        if not charges_positive:
            amount = -amount
        posted = None
        if posted_col:
            p = pd.to_datetime(r.get(posted_col), dayfirst=dayfirst, errors="coerce")
            posted = None if pd.isna(p) else p.date()
        mcc = ""
        if mcc_col and str(r.get(mcc_col) or "").strip().isdigit():
            mcc = str(r.get(mcc_col)).strip().zfill(4)
        confirmed = bool(mcc)
        if not mcc:
            cands = lookup(merchant, mappings)
            mcc = cands[0].mcc if cands and cands[0].confidence in ("confirmed", "high") else ""
            confirmed = bool(cands and cands[0].confidence == "confirmed")
        key = (card_id, when.date(), round(amount, 2), normalise_merchant(merchant))
        if key in seen:
            dupes += 1
            continue
        seen.add(key)
        rows.append(Transaction(
            txn_date=when.date(), amount=amount, merchant=merchant, card_id=card_id, mcc=mcc,
            mcc_confirmed=confirmed, spent_by=spent_by,
            status="posted" if posted else "pending", posted_date=posted,
        ))
    return ImportPreview(rows, dupes, skipped)
