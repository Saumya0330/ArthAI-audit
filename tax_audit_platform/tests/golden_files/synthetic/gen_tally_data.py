#!/usr/bin/env python3
"""Synthetic TallyPrime-style data generator (masters + vouchers) -> XML + JSON.
Usage: python gen_tally_data.py [--vouchers 300] [--seed 42] [--company "Demo Traders Pvt Ltd"] [--state Punjab]
Vouchers are balanced (sum of AMOUNT = 0) using Tally's sign convention:
  debit  -> ISDEEMEDPOSITIVE=Yes, AMOUNT negative
  credit -> ISDEEMEDPOSITIVE=No,  AMOUNT positive
"""
import argparse, json, random, datetime as dt
from xml.sax.saxutils import escape

ap = argparse.ArgumentParser()
ap.add_argument("--vouchers", type=int, default=300)
ap.add_argument("--seed", type=int, default=42)
ap.add_argument("--company", default="Demo Traders Pvt Ltd")
ap.add_argument("--state", default="Punjab")
ap.add_argument("--fy_start", default="2024-04-01")
a = ap.parse_args()
random.seed(a.seed)

# ---------- masters ----------
GROUPS = [("Sundry Debtors","Current Assets"),("Sundry Creditors","Current Liabilities"),
          ("Bank Accounts","Current Assets"),("Cash-in-Hand","Current Assets"),
          ("Sales Accounts","Primary"),("Purchase Accounts","Primary"),
          ("Duties & Taxes","Current Liabilities"),("Indirect Expenses","Primary")]
CUSTOMERS = [("Sharma Electronics","Punjab","03AABCS1234F1Z5"),("Gupta Traders","Delhi","07AABCG5678K1Z2"),
             ("Kaur Enterprises","Punjab","03AABCK9012L1Z8"),("Mehta & Sons","Maharashtra","27AABCM3456N1Z1"),
             ("Reddy Distributors","Telangana","36AABCR7890P1Z4"),("Singh Hardware","Punjab","03AABCS2468Q1Z6")]
VENDORS = [("Bharat Wholesale Supplies","Haryana","06AABCB1357R1Z3"),("Punjab Steel Works","Punjab","03AABCP2468S1Z7"),
           ("Western Packaging Co","Gujarat","24AABCW3579T1Z9"),("Eastern Components Ltd","West Bengal","19AABCE4680U1Z0")]
EXPENSES = ["Office Rent","Electricity Charges","Telephone & Internet","Freight Outward","Salaries","Repairs & Maintenance"]
STOCK = [("LED Bulb 9W",45,12),("Copper Wire 1.5mm",900,18),("Switch Board 6M",180,18),("Ceiling Fan 1200mm",1650,18),("MCB 32A",320,18)]

ledgers = []
for n,s,g in CUSTOMERS: ledgers.append(dict(name=n,parent="Sundry Debtors",state=s,gstin=g))
for n,s,g in VENDORS:   ledgers.append(dict(name=n,parent="Sundry Creditors",state=s,gstin=g))
ledgers += [dict(name="HDFC Bank A/c",parent="Bank Accounts"),dict(name="Cash",parent="Cash-in-Hand"),
            dict(name="Sales - GST",parent="Sales Accounts"),dict(name="Purchase - GST",parent="Purchase Accounts"),
            dict(name="CGST",parent="Duties & Taxes"),dict(name="SGST",parent="Duties & Taxes"),dict(name="IGST",parent="Duties & Taxes")]
ledgers += [dict(name=e,parent="Indirect Expenses") for e in EXPENSES]

# ---------- vouchers ----------
def money(x): return round(x + 1e-9, 2)
def entry(name, amt, debit):  # amt positive
    return dict(LEDGERNAME=name, ISDEEMEDPOSITIVE="Yes" if debit else "No",
                AMOUNT=f"{-amt if debit else amt:.2f}")

def gst_entries(base, rate, party_state, credit_side):
    """returns list of tax entries; same side (credit/debit) as `credit_side`"""
    out=[]; deb = not credit_side
    if party_state == a.state:
        h = money(base*rate/200); out += [entry("CGST",h,deb), entry("SGST",h,deb)]
    else:
        out.append(entry("IGST", money(base*rate/100), deb))
    return out

start = dt.date.fromisoformat(a.fy_start)
counters = {}
vouchers = []
for i in range(a.vouchers):
    d = start + dt.timedelta(days=random.randint(0,364))
    vt = random.choices(["Sales","Purchase","Receipt","Payment","Journal"],[40,25,15,15,5])[0]
    counters[vt] = counters.get(vt,0)+1
    v = dict(VCHTYPE=vt, DATE=d.strftime("%Y%m%d"), VOUCHERTYPENAME=vt, VOUCHERNUMBER=str(counters[vt]),
             NARRATION="", ENTRIES=[])
    if vt in ("Sales","Purchase"):
        sale = vt=="Sales"
        pn,ps,pg = random.choice(CUSTOMERS if sale else VENDORS)
        items=[]; base=0.0; rate=0
        for _ in range(random.randint(1,3)):
            nm,pr,rt = random.choice(STOCK); q=random.randint(1,50)
            amt = money(q*pr); base += amt; rate = rt
            items.append(dict(STOCKITEMNAME=nm, RATE=f"{pr:.2f}/Nos", BILLEDQTY=f"{q} Nos", AMOUNT=f"{amt:.2f}"))
        base=money(base); tax=gst_entries(base,rate,ps,credit_side=sale)
        total=money(base+sum(abs(float(t['AMOUNT'])) for t in tax))
        v.update(PARTYLEDGERNAME=pn, PARTYGSTIN=pg, PLACEOFSUPPLY=ps, ITEMS=items,
                 NARRATION=f"{vt} invoice to {pn}" if sale else f"Purchase bill from {pn}")
        v["ENTRIES"] = [entry(pn,total,sale), entry("Sales - GST" if sale else "Purchase - GST",base,not sale)] + tax
        v["REFERENCE"] = f"{'INV' if sale else 'BILL'}-{random.randint(1000,9999)}"
    elif vt=="Receipt":
        pn=random.choice(CUSTOMERS)[0]; amt=money(random.randint(5,150)*1000)
        v.update(PARTYLEDGERNAME=pn, NARRATION=f"Payment received from {pn}")
        v["ENTRIES"]=[entry(random.choice(["HDFC Bank A/c","Cash"]),amt,True), entry(pn,amt,False)]
    elif vt=="Payment":
        if random.random()<.5:
            pn=random.choice(VENDORS)[0]; v["NARRATION"]=f"Payment to {pn}"
        else:
            pn=random.choice(EXPENSES); v["NARRATION"]=f"{pn} paid"
        amt=money(random.randint(2,120)*1000); v["PARTYLEDGERNAME"]=pn
        v["ENTRIES"]=[entry(pn,amt,True), entry(random.choice(["HDFC Bank A/c","Cash"]),amt,False)]
    else:  # Journal
        e=random.choice(EXPENSES); amt=money(random.randint(1,30)*500)
        v["NARRATION"]="Provision entry"
        v["ENTRIES"]=[entry(e,amt,True), entry("Cash",amt,False)]
    assert abs(sum(float(x["AMOUNT"]) for x in v["ENTRIES"]))<0.01, v
    vouchers.append(v)
vouchers.sort(key=lambda v:(v["DATE"],v["VCHTYPE"]))

# ---------- XML writers ----------
def X(tag, val): return f"<{tag}>{escape(str(val))}</{tag}>"
def envelope(body, kind):
    return ('<ENVELOPE>\n <HEADER><VERSION>1</VERSION><STATUS>1</STATUS></HEADER>\n <BODY>\n  <DATA>\n'
            + body + '  </DATA>\n </BODY>\n</ENVELOPE>\n')

def ledger_xml(l):
    s = f'   <TALLYMESSAGE xmlns:UDF="TallyUDF">\n    <LEDGER NAME="{escape(l["name"])}" ACTION="Create">\n'
    s += f'     {X("NAME",l["name"])}\n     {X("PARENT",l["parent"])}\n'
    if "gstin" in l: s += f'     {X("PARTYGSTIN",l["gstin"])}\n     {X("LEDSTATENAME",l["state"])}\n     {X("COUNTRYNAME","India")}\n'
    return s + '    </LEDGER>\n   </TALLYMESSAGE>\n'

def voucher_xml(v):
    s = f'   <TALLYMESSAGE xmlns:UDF="TallyUDF">\n    <VOUCHER VCHTYPE="{v["VCHTYPE"]}" ACTION="Create" OBJVIEW="Accounting Voucher View">\n'
    for k in ("DATE","VOUCHERTYPENAME","VOUCHERNUMBER","REFERENCE","PARTYLEDGERNAME","PARTYGSTIN","PLACEOFSUPPLY","NARRATION"):
        if v.get(k): s += f'     {X(k,v[k])}\n'
    s += f'     {X("COMPANYNAME",a.company)}\n'
    for it in v.get("ITEMS",[]):
        s += '     <ALLINVENTORYENTRIES.LIST>\n' + "".join(f'      {X(k,x)}\n' for k,x in it.items()) + '     </ALLINVENTORYENTRIES.LIST>\n'
    for e in v["ENTRIES"]:
        s += '     <ALLLEDGERENTRIES.LIST>\n' + "".join(f'      {X(k,x)}\n' for k,x in e.items()) + '     </ALLLEDGERENTRIES.LIST>\n'
    return s + '    </VOUCHER>\n   </TALLYMESSAGE>\n'

open("masters.xml","w").write(envelope("".join(ledger_xml(l) for l in ledgers),"m"))
open("vouchers.xml","w").write(envelope("".join(voucher_xml(v) for v in vouchers),"v"))

# ---------- JSONEx (per TallyPrime 7.0 doc: lowercase keys, repeated tags -> arrays, status/tallymessage envelope) ----------
import uuid
def lc(o):
    if isinstance(o, dict): return {k.lower(): lc(x) for k, x in o.items()}
    if isinstance(o, list): return [lc(x) for x in o]
    return o

def vjson(v):
    o = {k: v[k] for k in ("DATE","VOUCHERTYPENAME","VOUCHERNUMBER","REFERENCE","PARTYLEDGERNAME","PARTYGSTIN","PLACEOFSUPPLY","NARRATION") if v.get(k)}
    o["COMPANYNAME"] = a.company
    if v.get("ITEMS"): o["ALLINVENTORYENTRIES.LIST"] = v["ITEMS"]
    o["ALLLEDGERENTRIES.LIST"] = v["ENTRIES"]
    meta = {"type": "Voucher", "vchtype": v["VCHTYPE"], "action": "Create", "guid": str(uuid.uuid5(uuid.NAMESPACE_OID, f'{v["VCHTYPE"]}-{v["VOUCHERNUMBER"]}-{v["DATE"]}'))}
    return {"metadata": meta, **lc(o)}

def ljson(l):
    o = {"NAME": l["name"], "PARENT": l["parent"]}
    if "gstin" in l: o.update(PARTYGSTIN=l["gstin"], LEDSTATENAME=l["state"], COUNTRYNAME="India")
    return {"metadata": {"type": "Ledger", "name": l["name"], "action": "Create"}, **lc(o)}

vmsgs = [vjson(v) for v in vouchers]; lmsgs = [ljson(l) for l in ledgers]

def export_response(msgs): return {"status": "1", "tallymessage": msgs}
def import_request(msgs, kind):
    var = "svMstImportFormat" if kind == "masters" else "svVchImportFormat"
    return {"headers": {"content-type": "application/json", "version": "1", "tallyrequest": "Import",
                        "type": "Data", "id": "All Masters" if kind == "masters" else "Vouchers"},
            "body": {"static_variables": [{"name": var, "value": "JSONEx"},
                                          {"name": "svCurrentCompany", "value": a.company}],
                     "tallymessage": msgs}}

for name, obj in [("masters_export_response", export_response(lmsgs)), ("vouchers_export_response", export_response(vmsgs)),
                  ("masters_import_request", import_request(lmsgs, "masters")), ("vouchers_import_request", import_request(vmsgs, "vouchers"))]:
    json.dump(obj, open(name + ".json", "w"), indent=1, ensure_ascii=False)

from collections import Counter
print("ledgers:",len(ledgers),"| vouchers:",dict(Counter(v["VCHTYPE"] for v in vouchers)))
