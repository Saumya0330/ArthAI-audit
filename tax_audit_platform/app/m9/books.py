"""Books-side GST register (M9 section 6). PURE: the audit population (``app.m6.helpers.Books``) in, one document per voucher out.

Direction: a voucher with lines on ``gst_input_*`` ledgers (or the reverse-charge liability ledger) is INWARD; one with ``gst_output_*`` lines
is OUTWARD; a voucher with both is not classified (listed in ``Register.unclassified``). Tax per component is signed so that every
document reads positive in its own direction; a credit note flips the sign. ``[VERIFY Tally conventions]``: a Debit Note voucher on the
inward side is a purchase return (a credit note from the supplier), a Credit Note voucher on the outward side is a sales return.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.m6 import helpers
from app.m9.normalize import ZERO, normalise_doc_no

COMPONENTS = ("igst", "cgst", "sgst", "cess")
INPUT_TAGS = {"gst_input_igst": "igst", "gst_input_cgst": "cgst", "gst_input_sgst": "sgst", "gst_input_cess": "cess"}
OUTPUT_TAGS = {"gst_output_igst": "igst", "gst_output_cgst": "cgst", "gst_output_sgst": "sgst", "gst_output_cess": "cess"}
RCM_TAG = "gst_rcm_payable"
SETTLEMENT_TAGS = frozenset({"cash", "bank", "bank_od"})


@dataclass
class BooksDoc:
    voucher_id: uuid.UUID
    voucher_key: str
    direction: str
    party_ledger_key: str | None
    party_name: str | None
    party_gstin: str | None
    party_registration_type: str | None
    doc_type: str
    doc_no: str | None
    doc_no_norm: str | None
    doc_no_is_fallback: bool
    doc_date: date
    voucher_date: date
    taxable_value: Decimal
    tax: dict[str, Decimal]
    rcm_tax: Decimal
    expense_ledgers: list[dict[str, Any]]
    narration: str | None

    @property
    def total_tax(self) -> Decimal:
        return sum(self.tax.values(), ZERO)


@dataclass
class Register:
    docs: list[BooksDoc] = field(default_factory=list)
    unclassified: list[dict[str, Any]] = field(default_factory=list)


def _doc_type(direction: str, base_type: str) -> str:
    b = (base_type or "").casefold()
    if direction == "inward":
        return "credit_note" if b == "debit note" else "debit_note" if b == "credit note" else "invoice"
    return "credit_note" if b == "credit note" else "debit_note" if b == "debit note" else "invoice"


def build_register(books: helpers.Books, reference_dates: dict[uuid.UUID, date | None]) -> Register:
    """One document per voucher that carries GST ledger lines. ``reference_dates``: voucher id -> supplier invoice date."""
    reg = Register()
    for v in books.vouchers:
        inp: dict[str, Decimal] = {}
        out: dict[str, Decimal] = {}
        rcm = ZERO
        tax_lines: set[int] = set()
        for i, ln in enumerate(v.lines):
            tags = ln.ledger.tags
            for tag, comp in INPUT_TAGS.items():
                if tag in tags:
                    inp[comp] = inp.get(comp, ZERO) + ln.debit - ln.credit
                    tax_lines.add(i)
            for tag, comp in OUTPUT_TAGS.items():
                if tag in tags:
                    out[comp] = out.get(comp, ZERO) + ln.credit - ln.debit
                    tax_lines.add(i)
            if RCM_TAG in tags:
                rcm += ln.credit - ln.debit
                tax_lines.add(i)
        if not inp and not out and rcm == 0:
            continue
        if out and (inp or rcm != 0):
            reg.unclassified.append({"voucher_key": v.key, "number": v.number, "date": v.day.isoformat(), "reason": "carries both input and output GST lines"})
            continue
        direction = "outward" if out else "inward"
        doc_type = _doc_type(direction, v.base_type)
        flip = Decimal(-1) if doc_type == "credit_note" else Decimal(1)
        party = books.ledgers.get(v.party_ledger_id) if v.party_ledger_id else None
        person = helpers.counterparty(v, books.ledgers)
        party_ledger = party if party is not None else (person.ledger if person else None)
        pa = (party_ledger.party or {}) if party_ledger is not None else {}
        taxable = ZERO
        expense: list[dict[str, Any]] = []
        for i, ln in enumerate(v.lines):
            if i in tax_lines or (party_ledger is not None and ln.ledger.id == party_ledger.id) or (ln.ledger.tags & SETTLEMENT_TAGS):
                continue
            net = (ln.debit - ln.credit) if direction == "inward" else (ln.credit - ln.debit)
            taxable += net
            expense.append({"ledger_key": ln.ledger.key, "name": ln.ledger.name, "head": ln.ledger.head, "subhead": ln.ledger.subhead, "amount": str(net)})
        tax = {c: (inp if direction == "inward" else out).get(c, ZERO) * flip for c in COMPONENTS}
        ref = (v.reference or "").strip()
        doc_no = ref or (v.number or "")
        reg.docs.append(BooksDoc(
            voucher_id=v.id, voucher_key=v.key, direction=direction, party_ledger_key=party_ledger.key if party_ledger is not None else None,
            party_name=party_ledger.name if party_ledger is not None else None, party_gstin=(pa.get("gstin") or None) and str(pa["gstin"]).strip().upper(),
            party_registration_type=pa.get("gst_registration_type") if party_ledger is not None else None, doc_type=doc_type, doc_no=doc_no or None,
            doc_no_norm=normalise_doc_no(doc_no), doc_no_is_fallback=(direction == "inward" and not ref),
            doc_date=(reference_dates.get(v.id) if direction == "inward" else None) or v.day, voucher_date=v.day,
            taxable_value=taxable * flip, tax=tax, rcm_tax=rcm * flip, expense_ledgers=expense, narration=v.narration))
    return reg
