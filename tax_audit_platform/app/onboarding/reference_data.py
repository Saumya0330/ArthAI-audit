"""Reference data for client onboarding (M2 §4, §5.6, §6.1, §6.3).

Everything legal lives here as DATA (never scattered ``if`` chains).
All items are ``[VERIFY]`` until the CA reviewer signs them off.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

# ---------------------------------------------------------------------------------------------
# Constitutions  [VERIFY]  (master plan §1; M2 §5.1, §5.6, §6.1)
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ConstitutionInfo:
    code: str
    label: str
    pan_chars: tuple[str, ...]
    required_member_roles: dict[str, int]  # role -> minimum count (huf karta: exactly 1, §5.6)
    exact_roles: frozenset[str] = frozenset()  # roles whose count must be exactly the minimum


CONSTITUTIONS: dict[str, ConstitutionInfo] = {
    c.code: c
    for c in (
        ConstitutionInfo("individual", "Individual / Proprietorship", ("P",), {}),
        ConstitutionInfo("huf", "Hindu Undivided Family", ("H",), {"karta": 1}, frozenset({"karta"})),
        ConstitutionInfo("partnership_firm", "Partnership firm", ("F",), {"partner": 2}),
        ConstitutionInfo("llp", "Limited Liability Partnership", ("F", "E"), {"designated_partner": 2}),
        ConstitutionInfo("aop", "Association of Persons", ("A",), {"member": 2}),
        ConstitutionInfo("boi", "Body of Individuals", ("B",), {"member": 2}),
        ConstitutionInfo("trust", "Trust", ("T",), {"trustee": 1}),
        ConstitutionInfo("ajp", "Artificial Juridical Person", ("J",), {}),
        ConstitutionInfo("local_authority", "Local authority", ("L",), {}),
        ConstitutionInfo("government", "Government", ("G",), {}),
    )
}

# PAN 4th character -> allowed constitution codes.  'C' (company) is rejected by the validator.
# 'E' for LLP: [VERIFY] whether such PANs are issued (M2 open question Q1 - accepted by default).
PAN_HOLDER_TYPES: dict[str, tuple[str, ...]] = {
    "P": ("individual",),
    "H": ("huf",),
    "F": ("partnership_firm", "llp"),
    "E": ("llp",),
    "A": ("aop",),
    "B": ("boi",),
    "T": ("trust",),
    "J": ("ajp",),
    "L": ("local_authority",),
    "G": ("government",),
}
PAN_COMPANY_CHAR = "C"

# ---------------------------------------------------------------------------------------------
# Enumerations stored as text (M2 §5)
# ---------------------------------------------------------------------------------------------
ONBOARDING_STATUSES = ("draft", "complete", "legacy", "archived")
GST_REGISTRATION_STATUSES = ("registered", "unregistered", "unknown")
GST_REGISTRATION_TYPES = ("regular", "composition", "casual", "sez_unit", "sez_developer", "isd", "other")  # [VERIFY]
GST_REGISTRATION_ACTIVITY = ("active", "cancelled", "suspended")
MEMBER_ROLES = ("partner", "designated_partner", "member", "trustee", "karta", "coparcener", "beneficiary")

YES_NO_UNKNOWN = ("yes", "no", "unknown")
ACTIVITY_TYPES = ("business", "profession", "both", "unknown")
PRESUMPTIVE_SCHEMES = ("none", "44AD", "44ADA", "44AE", "44BB", "44BBB", "unknown")
TAX_REGIMES = ("default_new", "opted_out_old", "not_applicable", "unknown")  # [VERIFY] Sec 115BAC scope
# Professions notified u/s 44AA [VERIFY list]
PROFESSION_CATEGORIES = (
    "legal", "medical", "engineering", "architecture", "accountancy",
    "technical_consultancy", "interior_decoration", "other_notified",
)

# ---------------------------------------------------------------------------------------------
# Rule pack selection  (master U1; M2 §6.4 step 5)
# ---------------------------------------------------------------------------------------------
IT2025_FIRST_FY_START = date(2026, 4, 1)  # Income-tax Act 2025 applies to previous years from this date [VERIFY]
RULE_PACK_IT1961 = "it1961"
RULE_PACK_IT2025 = "it2025"

# ---------------------------------------------------------------------------------------------
# GST state codes (M2 §6.3)  [VERIFY against the GST portal list]
# code -> (name, legacy)
# ---------------------------------------------------------------------------------------------
GST_STATES: dict[str, tuple[str, bool]] = {
    "01": ("Jammu & Kashmir", False), "02": ("Himachal Pradesh", False), "03": ("Punjab", False),
    "04": ("Chandigarh", False), "05": ("Uttarakhand", False), "06": ("Haryana", False),
    "07": ("Delhi", False), "08": ("Rajasthan", False), "09": ("Uttar Pradesh", False),
    "10": ("Bihar", False), "11": ("Sikkim", False), "12": ("Arunachal Pradesh", False),
    "13": ("Nagaland", False), "14": ("Manipur", False), "15": ("Mizoram", False),
    "16": ("Tripura", False), "17": ("Meghalaya", False), "18": ("Assam", False),
    "19": ("West Bengal", False), "20": ("Jharkhand", False), "21": ("Odisha", False),
    "22": ("Chhattisgarh", False), "23": ("Madhya Pradesh", False), "24": ("Gujarat", False),
    "25": ("Daman & Diu (legacy)", True),
    "26": ("Dadra & Nagar Haveli and Daman & Diu", False),
    "27": ("Maharashtra", False),
    "28": ("Andhra Pradesh (old)", True),
    "29": ("Karnataka", False), "30": ("Goa", False), "31": ("Lakshadweep", False),
    "32": ("Kerala", False), "33": ("Tamil Nadu", False), "34": ("Puducherry", False),
    "35": ("Andaman & Nicobar Islands", False), "36": ("Telangana", False),
    "37": ("Andhra Pradesh", False), "38": ("Ladakh", False),
    "97": ("Other Territory", False), "99": ("Centre Jurisdiction", False),
}
