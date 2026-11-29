"""Form 3CA / 3CB report body (rule 6G) and the facts both the document and the e-filing JSON are filled from.

The wording is the official text: Form 3CB from Notification S.O. 1902(E) of 25 July 2014 (Appendix II, Income-tax Rules 1962; `[VERIFY]` that it has not been amended since) and Form 3CA from the
current form published by the Income Tax Department (it includes the Aadhaar alternative). Only the placeholders of the form are filled; a placeholder that has no entered value stays visible as
``[to be entered]`` and is listed in ``Facts.missing`` (nothing is assumed). The ``I / we`` choice is the CA's per report (``report_options.style``), pre-filled "I" for a sole practitioner firm and "We" otherwise."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

BLANK = "[to be entered]"
PRONOUNS = {"I": {"I_We": "I", "My_Our": "My", "Me_Us": "Me", "i_we": "I", "my_our": "my", "me_us": "me"},
            "We": {"I_We": "We", "My_Our": "Our", "Me_Us": "Us", "i_we": "we", "my_our": "our", "me_us": "us"}}
NON_PROFIT = {"trust"}  # constitutions that default to an income and expenditure account; the CA can override per report
ACCOUNT_TEXT = {"profit_and_loss": "Profit and loss account", "income_and_expenditure": "Income and expenditure account"}
RESULT_WORDS = {"profit_and_loss": ("Profit", "Loss"), "income_and_expenditure": ("Surplus", "Deficit")}


@dataclass
class Facts:
    form: str
    style: str
    style_defaulted: bool
    account_type: str
    account_defaulted: bool
    name: str
    pan: str | None
    address_text: str | None
    fy_start: date
    fy_end: date
    signer: str | None
    membership_no: str | None
    place: str | None
    report_date: date | None
    udin: str | None
    head_office: str | None
    branches: int | None
    result: str | None  # Profit | Loss | Surplus | Deficit, from the M8 statements; None when M8 has not been run
    observations: list[str] = field(default_factory=list)
    other_law: dict[str, Any] = field(default_factory=dict)  # 3CA: act_code (the utility's two-digit code), other_act (text, when the Act is not in the list), audit_report_date (YYYY-MM-DD)
    other_auditor: dict[str, Any] = field(default_factory=dict)  # 3CA: the statutory auditor when it is NOT the signing member: firm_name
    firm_name: str | None = None
    frn: str | None = None
    firm_address: dict[str, Any] = field(default_factory=dict)  # the firm profile address, the same keys as a client address (line1, line2, city, state_code (GST), pincode)
    missing: list[str] = field(default_factory=list)

    @property
    def p(self) -> dict[str, str]:
        return PRONOUNS[self.style]


def address_text(addr: dict[str, Any] | None) -> str | None:
    if not addr:
        return None
    parts = [addr.get("line1"), addr.get("line2"), addr.get("city") or addr.get("district"), addr.get("pincode")]
    text = ", ".join(str(x).strip() for x in parts if x and str(x).strip())
    return text or None


def make_facts(form: str, client: Any, engagement: Any, particulars: dict[str, Any], member: Any, partner_count: int, pat: Decimal | None, profile: dict[str, Any] | None = None) -> Facts:
    opts = particulars.get("report_options") or {}
    style = opts.get("style")
    account = opts.get("account_type")
    account_type = account or ("income_and_expenditure" if (client.constitution or "") in NON_PROFIT else "profit_and_loss")
    result = None
    if pat is not None:
        profit, loss = RESULT_WORDS[account_type]
        result = profit if pat >= 0 else loss
    other = particulars.get("other_law") or {}
    f = Facts(form=form, style=style or ("I" if partner_count <= 1 else "We"), style_defaulted=style is None, account_type=account_type, account_defaulted=account is None,
              name=client.name, pan=client.pan, address_text=address_text(client.address), fy_start=engagement.fy_start, fy_end=engagement.fy_end,
              signer=member.name if member else None, membership_no=member.membership_no if member else None, place=particulars.get("place"),
              report_date=date.fromisoformat(particulars["report_date"]) if particulars.get("report_date") else None, udin=particulars.get("udin"),
              head_office=opts.get("head_office"), branches=opts.get("branches"), result=result,
              observations=[o["text"] for o in particulars.get("observations") or [] if o.get("text")], other_law=other,
              other_auditor=particulars.get("other_auditor") or {}, firm_name=(profile or {}).get("firm_name"), frn=(profile or {}).get("frn"), firm_address=(profile or {}).get("address") or {})
    need = {"the address of the assessee": f.address_text, "the signing member": f.signer, "the place": f.place, "the report date": f.report_date}
    if form == "3CB":
        need.update({"the head office (report options)": f.head_office, "the number of branches (report options)": f.branches})
    else:
        need.update({"the other law (other_law.act_code)": other.get("act_code"), "the date of the statutory audit report (other_law.audit_report_date)": other.get("audit_report_date"),
                     "the statutory auditor (other_auditor.firm_name, or none when the signing member audited)": (f.other_auditor.get("firm_name") if f.other_auditor else f.firm_name)})
    f.missing = [k for k, v in need.items() if v in (None, "")]
    return f


def _d(d: date | None) -> str:
    return d.strftime("%d-%m-%Y") if d else BLANK


def _v(x: Any) -> str:
    return BLANK if x in (None, "") else str(x)


def paragraphs(f: Facts) -> list[tuple[str, str]]:
    """``[(label, text)]`` of the report in order; the label is the paragraph number or the heading."""
    p = f.p
    acct = ACCOUNT_TEXT[f.account_type]
    ident = f"{f.name}, {_v(f.address_text)}, {_v(f.pan)}"
    if f.form == "3CB":
        out = [
            ("Title", "FORM NO. 3CB [See rule 6G(1)(b)] Audit report under section 44AB of the Income-tax Act, 1961, in the case of a person referred to in clause (b) of sub-rule (1) of rule 6G"),
            ("1", f"{p['I_We']} have examined the balance sheet as on {_d(f.fy_end)}, and the {acct.lower()} for the period beginning from {_d(f.fy_start)} to ending on {_d(f.fy_end)}, "
                  f"attached herewith, of {ident} (Name, Address, Permanent Account Number)."),
            ("2", f"{p['I_We']} certify that the balance sheet and the {acct.lower()} are in agreement with the books of account maintained at the head office at {_v(f.head_office)} and {_v(f.branches)} branches."),
            ("3(a)", f"{p['I_We']} report the following observations / comments / discrepancies / inconsistencies; if any: None recorded."),
            ("3(b)(A)", f"Subject to above, {p['I_We']} have obtained all the information and explanations which, to the best of {p['my_our']} knowledge and belief, were necessary for the purpose of the audit."),
            ("3(b)(B)", f"In {p['my_our']} opinion, proper books of account have been kept by the head office and branches of the assessee so far as appears from {p['my_our']} examination of the books."),
            ("3(b)(C)", f"In {p['my_our']} opinion and to the best of {p['my_our']} information and according to the explanations given to {p['me_us']}, the said accounts, read with notes thereon, if any, give a true and fair view: "
                        f"(i) in the case of the balance sheet, of the state of the affairs of the assessee as at 31st March, {f.fy_end.year}; and (ii) in the case of the {acct.lower()}, of the "
                        f"{_result_phrase(f)} of the assessee for the year ended on that date."),
            ("4", "The statement of particulars required to be furnished under section 44AB is annexed herewith in Form No. 3CD."),
            ("5", f"In {p['my_our']} opinion and to the best of {p['my_our']} information and according to explanations given to {p['me_us']}, the particulars given in the said Form No. 3CD are true and correct "
                  f"subject to following observations/qualifications, if any:"),
        ]
    else:
        o = f.other_law
        out = [
            ("Title", "FORM NO. 3CA [See rule 6G(1)(a)] Audit report under section 44AB of the Income-tax Act, 1961, in a case where the accounts of the business or profession of a person have been audited under any other law"),
            ("1", f"{p['I_We']} report that the statutory audit of {ident} (Name and address of the assessee with Permanent Account Number or Aadhaar Number) was conducted by {_v(auditor_text(f))} "
                  f"in pursuance of the provisions of the {_v(act_text(f))}, and {p['I_We']} annex hereto a copy of their audit report dated {_v(o.get('audit_report_date'))} along with a copy of each of: "
                  f"(a) the audited {acct.lower()} for the period beginning from {_d(f.fy_start)} to ending on {_d(f.fy_end)}; (b) the audited balance sheet as at {_d(f.fy_end)}; and "
                  f"(c) documents declared by the said Act to be part of, or annexed to, the {acct.lower()} and balance sheet."),
            ("2", "The statement of particulars required to be furnished under section 44AB is annexed herewith in Form No. 3CD."),
            ("3", f"In {p['my_our']} opinion and to the best of {p['my_our']} information and according to examination of books of account including other relevant documents and explanations given to {p['me_us']}, "
                  f"the particulars given in the said Form No. 3CD are true and correct subject to the following observations/qualifications, if any:"),
        ]
    obs = f.observations or ["None"]
    out += [(f"  {chr(97 + i)}.", t) for i, t in enumerate(obs)]
    sig = f"{_v(f.signer)}, membership no. {_v(f.membership_no)}"
    out += [("Signature", f"(Signature and stamp/seal of the signatory) {sig}"), ("Place", _v(f.place)), ("Date", _d(f.report_date)), ("UDIN", _v(f.udin)),
            ("Notes", "1. Delete whichever is not applicable. 2. This report has to be signed by a person eligible to sign the report as per the provisions of section 44AB of the Income-tax Act, 1961. "
                      "3. Where any of the requirements in this Form is answered in the negative or with qualification, give reasons therefor. 4. The person who signs this audit report shall indicate reference of his "
                      "membership number / certificate of practice number / authority under which he is entitled to sign this report.")]
    return out


def act_text(f: Facts) -> str | None:
    """The name of the other law: the utility's list entry for ``other_law.act_code``, or ``other_law.other_act`` for an Act that is not in the list."""
    from app.m12.efiling import act_name  # noqa: PLC0415

    code = f.other_law.get("act_code")
    return (f.other_law.get("other_act") if code and act_name(code) in (None, "Other") else act_name(code)) if code else None


def auditor_text(f: Facts) -> str | None:
    """Who conducted the statutory audit: me / us when the signing member did, M/s <firm> when another auditor did (the wording of the form)."""
    if f.other_auditor.get("firm_name"):
        return f"M/s {f.other_auditor['firm_name']}"
    return f.p["me_us"]


def _result_phrase(f: Facts) -> str:
    profit, loss = RESULT_WORDS[f.account_type]
    return f"{f.result.lower()}" if f.result else f"{profit.lower()} / {loss.lower()} {BLANK}"
