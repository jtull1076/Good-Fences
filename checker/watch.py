#!/usr/bin/env python3
"""
Fayetteville Property Updates - checker.

Reads every watched address from Supabase, searches each one ONCE in the
city's Civic Access (EnerGov) portal, compares with the last results, and
emails each subscriber about the addresses they watch that changed.

    python watch.py                 # daily check
    python watch.py --monthly       # daily check + monthly summary emails
    python watch.py --dump "123 W EXAMPLE ST"   # print raw portal results for one address
    python watch.py --dry-run       # check and print, but don't save or email

Environment (GitHub Actions secrets):
    SUPABASE_URL, SUPABASE_SERVICE_KEY
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, EMAIL_FROM (optional)
    SITE_URL            link to the watch page, included in emails
    ENERGOV_TENANT_NAME optional, if the portal needs it (see README)
"""

import argparse
import hashlib
import html
import json
import os
import re
import smtplib
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import requests

# --- EnerGov portal --------------------------------------------------------
BASE_URL = "https://egov.fayetteville-ar.gov/energov_prod/selfservice"
SEARCH_URL = f"{BASE_URL}/api/energov/search/search"
EXTRA_HEADERS = {
    "tenantId": os.environ.get("ENERGOV_TENANT_ID") or "1",
    "tenantName": os.environ.get("ENERGOV_TENANT_NAME") or "Fayetteville, Arkansas",
    "Tyler-TenantUrl": os.environ.get("ENERGOV_TENANT_NAME") or "Fayetteville, Arkansas",
    "Tyler-Tenant-Culture": "en-US",
}
# Copied from the portal's own search request (Dec 2026). "Keyword" is
# replaced per address. The portal crashes if the *Criteria blocks are missing.
SEARCH_BODY = json.loads("""
{"Keyword": "", "ExactMatch": true, "SearchModule": 1, "FilterModule": 1,
 "SearchMainAddress": false,
 "PlanCriteria": {"PlanNumber": null, "PlanTypeId": null, "PlanWorkclassId": null, "PlanStatusId": null, "ProjectName": null, "ApplyDateFrom": null, "ApplyDateTo": null, "ExpireDateFrom": null, "ExpireDateTo": null, "CompleteDateFrom": null, "CompleteDateTo": null, "Address": null, "Description": null, "SearchMainAddress": false, "ContactId": null, "ParcelNumber": null, "TypeId": null, "WorkClassIds": null, "ExcludeCases": null, "EnableDescriptionSearch": false, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "PermitCriteria": {"PermitNumber": null, "PermitTypeId": null, "PermitWorkclassId": null, "PermitStatusId": null, "ProjectName": null, "IssueDateFrom": null, "IssueDateTo": null, "Address": null, "Description": null, "ExpireDateFrom": null, "ExpireDateTo": null, "FinalDateFrom": null, "FinalDateTo": null, "ApplyDateFrom": null, "ApplyDateTo": null, "SearchMainAddress": false, "ContactId": null, "TypeId": null, "WorkClassIds": null, "ParcelNumber": null, "ExcludeCases": null, "EnableDescriptionSearch": false, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "InspectionCriteria": {"Keyword": null, "ExactMatch": false, "Complete": null, "InspectionNumber": null, "InspectionTypeId": null, "InspectionStatusId": null, "RequestDateFrom": null, "RequestDateTo": null, "ScheduleDateFrom": null, "ScheduleDateTo": null, "Address": null, "SearchMainAddress": false, "ContactId": null, "TypeId": [], "WorkClassIds": [], "ParcelNumber": null, "DisplayCodeInspections": false, "ExcludeCases": [], "ExcludeFilterModules": [], "HiddenInspectionTypeIDs": null, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "CodeCaseCriteria": {"CodeCaseNumber": null, "CodeCaseTypeId": null, "CodeCaseStatusId": null, "ProjectName": null, "OpenedDateFrom": null, "OpenedDateTo": null, "ClosedDateFrom": null, "ClosedDateTo": null, "Address": null, "ParcelNumber": null, "Description": null, "SearchMainAddress": false, "RequestId": null, "ExcludeCases": null, "ContactId": null, "EnableDescriptionSearch": false, "HiddenCodeCaseTypeIds": null, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "RequestCriteria": {"RequestNumber": null, "RequestTypeId": null, "RequestStatusId": null, "ProjectName": null, "EnteredDateFrom": null, "EnteredDateTo": null, "DeadlineDateFrom": null, "DeadlineDateTo": null, "CompleteDateFrom": null, "CompleteDateTo": null, "Address": null, "ParcelNumber": null, "SearchMainAddress": false, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "BusinessLicenseCriteria": {"LicenseNumber": null, "LicenseTypeId": null, "LicenseClassId": null, "LicenseStatusId": null, "BusinessStatusId": null, "LicenseYear": null, "ApplicationDateFrom": null, "ApplicationDateTo": null, "IssueDateFrom": null, "IssueDateTo": null, "ExpirationDateFrom": null, "ExpirationDateTo": null, "SearchMainAddress": false, "CompanyTypeId": null, "CompanyName": null, "BusinessTypeId": null, "Description": null, "CompanyOpenedDateFrom": null, "CompanyOpenedDateTo": null, "CompanyClosedDateFrom": null, "CompanyClosedDateTo": null, "LastAuditDateFrom": null, "LastAuditDateTo": null, "ParcelNumber": null, "Address": null, "TaxID": null, "DBA": null, "ExcludeCases": null, "TypeId": null, "WorkClassIds": null, "ContactId": null, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "ProfessionalLicenseCriteria": {"LicenseNumber": null, "HolderFirstName": null, "HolderMiddleName": null, "HolderLastName": null, "HolderCompanyName": null, "LicenseTypeId": null, "LicenseClassId": null, "LicenseStatusId": null, "IssueDateFrom": null, "IssueDateTo": null, "ExpirationDateFrom": null, "ExpirationDateTo": null, "ApplicationDateFrom": null, "ApplicationDateTo": null, "Address": null, "MainParcel": null, "SearchMainAddress": false, "ExcludeCases": null, "TypeId": null, "WorkClassIds": null, "ContactId": null, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "LicenseCriteria": {"LicenseNumber": null, "LicenseTypeId": null, "LicenseClassId": null, "LicenseStatusId": null, "BusinessStatusId": null, "ApplicationDateFrom": null, "ApplicationDateTo": null, "IssueDateFrom": null, "IssueDateTo": null, "ExpirationDateFrom": null, "ExpirationDateTo": null, "SearchMainAddress": false, "CompanyTypeId": null, "CompanyName": null, "BusinessTypeId": null, "Description": null, "CompanyOpenedDateFrom": null, "CompanyOpenedDateTo": null, "CompanyClosedDateFrom": null, "CompanyClosedDateTo": null, "LastAuditDateFrom": null, "LastAuditDateTo": null, "ParcelNumber": null, "Address": null, "TaxID": null, "DBA": null, "ExcludeCases": null, "TypeId": null, "WorkClassIds": null, "ContactId": null, "HolderFirstName": null, "HolderMiddleName": null, "HolderLastName": null, "MainParcel": null, "EnableDescriptionSearchForBLicense": false, "EnableDescriptionSearchForPLicense": false, "EnableDescriptionSearchForOperationalPermit": false, "IsOperationalPermit": false, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "ProjectCriteria": {"ProjectNumber": null, "ProjectName": null, "Address": null, "ParcelNumber": null, "StartDateFrom": null, "StartDateTo": null, "ExpectedEndDateFrom": null, "ExpectedEndDateTo": null, "CompleteDateFrom": null, "CompleteDateTo": null, "Description": null, "SearchMainAddress": false, "ContactId": null, "TypeId": null, "ExcludeCases": null, "EnableDescriptionSearch": false, "PageNumber": 0, "PageSize": 0, "SortBy": null, "SortAscending": false},
 "ExcludeCases": null, "HiddenInspectionTypeIDs": null,
 "PageNumber": 1, "PageSize": 100, "SortBy": null, "SortAscending": true}
""")
IGNORE_FIELDS = {"Highlights", "Highlight", "HighlightText", "Score", "SearchScore"}
# Record types as the city's portal numbers them, and each one's page on the portal.
MODULE_NAMES = {2: "Permit", 3: "Plan", 4: "Inspection", 5: "Code case", 6: "Request",
                8: "Business license", 11: "Project"}
PORTAL_PATHS = {2: "permit/", 3: "plan/", 4: "inspectionDetail/inspection/", 5: "code/",
                6: "request/", 8: "businessLicense/", 11: "project/"}
# Fields that change without meaning anything to a reader (internal ids, address formatting).
def is_noise(field):
    last = field.split(".")[-1]
    return last.endswith("Id") or field.startswith("Address") or field in ("MainParcel",)
PAUSE_BETWEEN_SEARCHES = 4  # seconds; be polite to the city's server

# --- Supabase / email ------------------------------------------------------
SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY") or ""
SMTP_HOST = os.environ.get("SMTP_HOST") or ""
SMTP_PORT = int(os.environ.get("SMTP_PORT") or "587")
SMTP_USER = os.environ.get("SMTP_USER") or ""
SMTP_PASS = os.environ.get("SMTP_PASS") or ""
EMAIL_FROM = os.environ.get("EMAIL_FROM") or SMTP_USER
SITE_URL = os.environ.get("SITE_URL") or ""


# ===========================================================================
# Portal
# ===========================================================================
def fetch_records(address):
    headers = {
        "Content-Type": "application/json;charset=UTF-8",
        "Accept": "application/json, text/plain, */*",
        "User-Agent": "Mozilla/5.0 (neighborhood property-watch script)",
        "Origin": BASE_URL.split("/energov_prod")[0],
        "Referer": f"{BASE_URL}/",
        **{k: v for k, v in EXTRA_HEADERS.items() if v},
    }
    body = dict(SEARCH_BODY, Keyword=address)
    records, page = [], 1
    while True:
        body["PageNumber"] = page
        url = SEARCH_URL
        for _ in range(5):
            # Don't let requests follow redirects: it would turn the POST into a GET.
            r = requests.post(url, json=body, headers=headers, timeout=30, allow_redirects=False)
            if r.status_code in (301, 302, 303, 307, 308):
                url = requests.compat.urljoin(url, r.headers.get("Location", ""))
                print(f"Portal redirected search to: {url}", file=sys.stderr)
                continue
            break
        if r.status_code >= 400:
            raise RuntimeError(f"Portal returned {r.status_code} from {url}: {r.text[:300]}")
        try:
            data = r.json()
        except ValueError:
            raise RuntimeError(f"Portal sent non-JSON from {url} "
                               f"({r.headers.get('Content-Type')}): {r.text[:300]}")
        result = data.get("Result") or {}
        if data.get("Success") is False or not isinstance(result, dict):
            raise RuntimeError(f"Portal error: {json.dumps(data)[:300]}")
        batch = result.get("EntityResults") or []
        records.extend(batch)
        if page >= (result.get("TotalPages") or 1) or not batch:
            return records
        page += 1


def flatten(obj, prefix=""):
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k not in IGNORE_FIELDS:
                out.update(flatten(v, f"{prefix}{k}."))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(flatten(v, f"{prefix}{i}."))
    else:
        out[prefix.rstrip(".")] = obj
    return out


def record_key(rec):
    for k in ("CaseNumber", "CaseId", "Id", "EntityId"):
        if rec.get(k):
            return f"{rec.get('ModuleName', '')}:{rec[k]}"
    return hashlib.sha1(json.dumps(rec, sort_keys=True).encode()).hexdigest()[:12]


def describe(rec):
    mod = rec.get("ModuleName")
    mod = MODULE_NAMES.get(mod, f"Module {mod}") if isinstance(mod, int) else mod
    parts = [mod, rec.get("CaseNumber"), rec.get("CaseType"), rec.get("CaseWorkclass")]
    label = " | ".join(str(p) for p in parts if p) or "(record)"
    return f"{label} [{rec['CaseStatus']}]" if rec.get("CaseStatus") else label


def diff_items(old, new):
    """Structured changes: [{"kind": "new"|"changed"|"removed", "rec": {...}, "fields": [(f, a, b)]}]"""
    items = []
    for key, rec in new.items():
        if key not in old:
            items.append({"kind": "new", "rec": rec, "fields": []})
            continue
        a, b = flatten(old[key]), flatten(rec)
        fields = [(f, a.get(f), b.get(f)) for f in sorted(set(a) | set(b))
                  if a.get(f) != b.get(f) and not is_noise(f)]
        if fields:
            items.append({"kind": "changed", "rec": rec, "fields": fields})
    for key, rec in old.items():
        if key not in new:
            items.append({"kind": "removed", "rec": rec, "fields": []})
    return items


def item_text(item):
    """The compact text form stored in change_log (the web page reads this format)."""
    head = {"new": "NEW", "changed": "CHANGED", "removed": "NO LONGER LISTED"}[item["kind"]]
    lines = [f"{head}: {describe(item['rec'])}"]
    lines += [f"    {f}: {a!r} -> {b!r}" for f, a, b in item["fields"]]
    return "\n".join(lines)


def diff(old, new):
    return [item_text(i) for i in diff_items(old, new)]


# --- Plain-language sentences for emails -----------------------------------
FIELD_LABELS = {"CaseStatus": "Status", "CaseType": "Type", "CaseWorkclass": "Work class"}


def nice_value(v):
    if v in (None, ""):
        return ""
    if isinstance(v, str) and re.match(r"^\d{4}-\d\d-\d\dT", v):
        try:
            d = datetime.fromisoformat(v)
            return f"{d:%b} {d.day}, {d.year}"
        except ValueError:
            pass
    return str(v)


def field_label(f):
    last = f.split(".")[-1]
    if last in FIELD_LABELS:
        return FIELD_LABELS[last]
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", last).lower()
    return words[:1].upper() + words[1:]


def record_link(rec):
    path = PORTAL_PATHS.get(rec.get("ModuleName"))
    return f"{BASE_URL}#/{path}{rec['CaseId']}" if path and rec.get("CaseId") else ""


def item_sentences(item):
    """Returns [(plain_text, html)] sentences describing one change."""
    rec = item["rec"]
    kind_name = MODULE_NAMES.get(rec.get("ModuleName"), "Record")
    num = rec.get("CaseNumber") or "record"
    link = record_link(rec)
    num_html = (f'<a href="{html.escape(link)}" style="color:#0B5CAD;font-weight:600">{html.escape(num)}</a>'
                if link else f"<strong>{html.escape(num)}</strong>")
    if item["kind"] == "new":
        typ = rec.get("CaseType") or ""
        status = rec.get("CaseStatus") or ""
        tail = (f", {typ}" if typ else "") + (f" ({status})" if status else "")
        return [(f"New {kind_name.lower()} {num}{tail}",
                 f"New {html.escape(kind_name.lower())} {num_html}{html.escape(tail)}")]
    if item["kind"] == "removed":
        return [(f"{kind_name} {num} is no longer listed",
                 f"{html.escape(kind_name)} {num_html} is no longer listed")]
    out = []
    for f, a, b in item["fields"][:4]:
        label, a, b = field_label(f), nice_value(a), nice_value(b)
        if b:
            frm = f" from {a}" if a else ""
            out.append((f"{label} of {num} changed{frm} to {b}",
                        f"{html.escape(label)} of {num_html} changed{html.escape(frm)} to <strong>{html.escape(b)}</strong>"))
        else:
            out.append((f"{label} of {num} was cleared",
                        f"{html.escape(label)} of {num_html} was cleared"))
    return out or [(f"{kind_name} {num} was updated", f"{html.escape(kind_name)} {num_html} was updated")]


# ===========================================================================
# Supabase (REST, service-role key)
# ===========================================================================
def sb(method, path, **kw):
    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }
    if not SUPABASE_KEY.startswith("sb_"):
        # Legacy JWT service_role key also wants the Authorization header.
        # New sb_secret_ keys go only in the apikey header.
        headers["Authorization"] = f"Bearer {SUPABASE_KEY}"
    r = requests.request(method, f"{SUPABASE_URL}/rest/v1/{path}", headers=headers, timeout=30, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"Supabase {method} {path}: {r.status_code} {r.text[:300]}")
    return r.json() if r.text else None


def load_watchlist():
    return sb("GET", "watched_addresses", params={
        "select": "id,address,last_records,last_changed_at,"
                  "subscriptions(profiles(email,monthly_digest)),change_log(changed_at,summary)",
        "order": "id",
    })


def save_result(addr_id, records, changed, now):
    patch = {
        "last_records": records,
        "record_count": len(records),
        "last_checked_at": now.isoformat(),
    }
    if changed:
        patch["last_changed_at"] = now.isoformat()
    sb("PATCH", f"watched_addresses?id=eq.{addr_id}", json=patch)


def log_change(addr_id, summary, now):
    sb("POST", "change_log", json={"address_id": addr_id, "summary": summary[:4000],
                                   "changed_at": now.isoformat()})


# ===========================================================================
# Email
# ===========================================================================
def send_email(to, subject, body, dry_run=False, html_body=None):
    footer = "\n\n--\nManage your addresses: " + SITE_URL if SITE_URL else ""
    footer += f"\nCity portal: {BASE_URL}#/home"
    if dry_run or not SMTP_HOST:
        print(f"\n--- email to {to}: {subject}\n{body}{footer}\n")
        return
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, EMAIL_FROM, to
    msg.set_content(body + footer)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
        s.starttls()
        s.login(SMTP_USER, SMTP_PASS)
        s.send_message(msg)


def subscribers(row):
    return [s["profiles"] for s in (row.get("subscriptions") or []) if s.get("profiles")]


# ===========================================================================
# Main
# ===========================================================================
def run_check(rows, now, dry_run):
    """Returns (alerts_by_email, errors)."""
    alerts = defaultdict(list)          # email -> [(address, [changes])]
    errors = []
    first = True
    for row in rows:
        subs = subscribers(row)
        if not subs:
            continue
        if not first:
            time.sleep(PAUSE_BETWEEN_SEARCHES)
        first = False
        addr = row["address"]
        try:
            records = fetch_records(addr)
        except Exception as e:
            errors.append(f"{addr}: {e}")
            continue

        old = {record_key(r): r for r in (row.get("last_records") or [])}
        new = {record_key(r): r for r in records}

        if row.get("last_records") is None:           # first check: baseline only
            print(f"{addr}: baseline saved ({len(records)} records)")
            if not dry_run:
                save_result(row["id"], records, changed=False, now=now)
            continue

        if old and not new:
            # Everything vanished at once - almost certainly a portal hiccup, not real.
            errors.append(f"{addr}: search returned 0 records (had {len(old)}); skipped")
            continue

        items = diff_items(old, new)
        print(f"{addr}: {len(records)} records, {len(items)} change(s)")
        if not dry_run:
            save_result(row["id"], records, changed=bool(items), now=now)
        if items:
            if not dry_run:
                log_change(row["id"], "\n".join(item_text(i) for i in items), now)
            for p in subs:
                alerts[p["email"]].append((addr, items))
    return alerts, errors


EMAIL_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
# Small colored tags, same as the web page.
TAGS = {"new": ("New", "#DAFBE1", "#1A7F37"), "changed": ("Changed", "#FBEFFF", "#8250DF"),
        "removed": ("Removed", "#EFF2F5", "#59636E")}


def email_tag(kind):
    label, bg, fg = TAGS[kind]
    return (f'<span style="display:inline-block;font-size:12px;line-height:16px;padding:1px 7px;'
            f'border-radius:10px;background:{bg};color:{fg};white-space:nowrap">{label}</span>')


def build_alert_email(per_address, now):
    """per_address: [(address, [items])] -> (subject, text, html)"""
    n = len(per_address)
    subject = f"Update at {per_address[0][0]}" if n == 1 else f"Updates at {n} of your addresses"
    local = now.astimezone()
    day = f"{local:%b} {local.day}, {local.year}"

    first = item_sentences(per_address[0][1][0])[0][0] if per_address[0][1] else subject
    preheader = f"{per_address[0][0]}: {first}"
    text = f"Changes found in the city's records on {day}.\n"
    blocks = []
    for addr, items in per_address:
        rows = []
        for item in items:
            sentences = item_sentences(item)
            text += "" if rows else f"\n{addr}\n"
            text += "".join(f"- {t}\n" for t, _ in sentences)
            rows.append(
                f'<tr><td style="padding:8px 12px;border-top:1px solid #E6EAEF;vertical-align:top;width:70px">{email_tag(item["kind"])}</td>'
                f'<td style="padding:8px 12px 8px 0;border-top:1px solid #E6EAEF;font-size:14px;line-height:20px;color:#1F2328">'
                + "<br>".join(h for _, h in sentences) + "</td></tr>")
        count = f"{len(items)} change" + ("" if len(items) == 1 else "s")
        blocks.append(
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="border:1px solid #D1D9E0;border-radius:6px;border-collapse:separate;margin:0 0 12px;background:#FFFFFF">'
            f'<tr><td colspan="2" style="padding:8px 12px;background:#F6F8FA;border-radius:6px 6px 0 0;font-size:14px;font-weight:600;color:#1F2328">'
            f'{html.escape(addr)}<span style="float:right;font-weight:400;font-size:13px;color:#59636E">{count}</span></td></tr>'
            + "".join(rows) + "</table>")
    manage = (f'<a href="{html.escape(SITE_URL)}" style="color:#0B5CAD">Open your dashboard</a> &nbsp;|&nbsp; ' if SITE_URL else "")
    html_body = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light only"><title>{html.escape(subject)}</title></head>
<body style="margin:0;padding:0;background:#F6F8FA">
<div style="display:none;max-height:0;overflow:hidden">{html.escape(preheader)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F6F8FA">
<tr><td align="center" style="padding:20px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;font-family:{EMAIL_FONT};color:#1F2328">
<tr><td style="padding:0 0 12px;font-size:15px;font-weight:600">Fayetteville Property Updates
 <span style="float:right;font-weight:400;font-size:13px;color:#59636E">{html.escape(day)}</span></td></tr>
<tr><td style="padding:0 0 10px;font-size:13px;color:#59636E">Changes found in the city's records today.</td></tr>
<tr><td>{''.join(blocks)}</td></tr>
<tr><td style="padding:4px 0 0;font-size:12px;line-height:18px;color:#59636E">
 {manage}<a href="{BASE_URL}#/home" style="color:#0B5CAD">Civic Access portal</a><br>
 Not affiliated with the City of Fayetteville. Record numbers link to the city's page for each record.
 Turn off these emails by removing the address from your dashboard.
</td></tr>
</table></td></tr></table></body></html>"""
    return subject, text, html_body


def send_alerts(alerts, now, dry_run):
    for email, per_address in alerts.items():
        subject, text, html_body = build_alert_email(per_address, now)
        send_email(email, subject, text, dry_run, html_body=html_body)


def sample_alert(now):
    """Made-up changes for previews and test emails."""
    permit = {"CaseNumber": "BLDC-2026-001234", "ModuleName": 2, "CaseType": "Commercial Alteration",
              "CaseStatus": "Issued", "CaseId": "00000000-0000-0000-0000-000000000000"}
    insp = {"CaseNumber": "INSP-038932-2026", "ModuleName": 4, "CaseType": "Building Final",
            "CaseStatus": "Scheduled", "CaseId": "00000000-0000-0000-0000-000000000001"}
    code = {"CaseNumber": "CVZD-2026-000412", "ModuleName": 5, "CaseType": "Zoning/Development",
            "CaseStatus": "Open", "CaseId": "00000000-0000-0000-0000-000000000002"}
    return [
        ("113 W MOUNTAIN ST", [
            {"kind": "changed", "rec": permit, "fields": [("CaseStatus", "In Review", "Issued"),
                                                           ("IssueDate", None, "2026-12-30T00:00:00")]},
            {"kind": "new", "rec": insp, "fields": []},
        ]),
        ("2510 N COLLEGE AVE", [{"kind": "new", "rec": code, "fields": []}]),
    ]


def summary_line(summary):
    """First line of a change_log entry -> (kind, plain text).
    'CHANGED: Permit | BLDC-2026-001234 | Commercial Alteration [Issued]'"""
    first = (summary or "").splitlines()[0] if summary else ""
    kind, _, rest = first.partition(": ")
    kind = {"NEW": "new", "CHANGED": "changed", "REMOVED": "removed"}.get(kind.strip().upper())
    if not kind:
        return None, first
    parts = [x.strip() for x in rest.split("|")]
    line = " ".join(x for x in parts if x)
    return kind, re.sub(r"\s*\[([^\]]+)\]$", r" (\1)", line)


def build_summary_email(my_rows, now):
    """my_rows: watched_addresses rows (with change_log) -> (subject, text, html)"""
    since = now - timedelta(days=31)
    month = (now - timedelta(days=1)).astimezone().strftime("%B")
    changed_rows, quiet_rows = [], []
    for row in my_rows:
        logs = [c for c in (row.get("change_log") or [])
                if datetime.fromisoformat(c["changed_at"]) >= since]
        logs.sort(key=lambda c: c["changed_at"], reverse=True)
        (changed_rows if logs else quiet_rows).append((row, logs))
    n_changed = len(changed_rows)
    subject = (f"Fayetteville Property Updates: {month} summary, "
               + (f"changes at {n_changed} address" + ("" if n_changed == 1 else "es") if n_changed else "no changes"))
    intro = (f"{n_changed} of your {len(my_rows)} addresses had changes in {month}." if n_changed
             else f"No changes in {month} at any of your {len(my_rows)} addresses.")
    text = intro + "\n"

    def when(iso):
        d = datetime.fromisoformat(iso).astimezone()
        return f"{d:%b} {d.day}"

    td = 'style="padding:8px 12px;border-top:1px solid #E6EAEF;font-size:14px;line-height:20px;vertical-align:top"'
    rows_html = []
    for row, logs in changed_rows + quiet_rows:
        n_rec = len(row.get("last_records") or [])
        if logs:
            status = email_tag("changed")
            last = when(logs[0]["changed_at"])
            details = []
            for c in logs[:5]:
                kind, line = summary_line(c.get("summary"))
                details.append(f'{email_tag(kind) + " " if kind else ""}{html.escape(line)}'
                               f' <span style="color:#59636E">{when(c["changed_at"])}</span>')
            if len(logs) > 5:
                details.append(f'<span style="color:#59636E">and {len(logs) - 5} more</span>')
            text += f"\n{row['address']}: {len(logs)} change(s), latest {last}\n"
            text += "".join(f"- {when(c['changed_at'])}: {summary_line(c.get('summary'))[1]}\n" for c in logs[:5])
            extra = ('<tr><td colspan="4" style="padding:0 12px 10px;font-size:13px;line-height:20px;color:#1F2328">'
                     + "<br>".join(details) + "</td></tr>")
        else:
            status = ('<span style="display:inline-block;font-size:12px;line-height:16px;padding:1px 7px;'
                      'border-radius:10px;background:#EFF2F5;color:#59636E;white-space:nowrap">No change</span>')
            last = when(row["last_changed_at"]) if row.get("last_changed_at") else "None"
            text += f"\n{row['address']}: no changes ({n_rec} records on file)\n"
            extra = ""
        rows_html.append(
            f'<tr><td {td}><strong>{html.escape(row["address"])}</strong></td><td {td}>{status}</td>'
            f'<td {td} align="right">{n_rec}</td><td {td} style="padding:8px 12px;border-top:1px solid #E6EAEF;'
            f'font-size:14px;line-height:20px;white-space:nowrap">{last}</td></tr>{extra}')
    th = 'style="padding:6px 12px;font-size:12px;font-weight:600;color:#59636E;text-align:left;background:#F6F8FA"'
    table = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
             f'style="border:1px solid #D1D9E0;border-radius:6px;border-collapse:separate;background:#FFFFFF;margin:0 0 12px">'
             f'<tr><td {th}>Address</td><td {th}>Status</td><td {th} align="right">Records</td><td {th}>Last change</td></tr>'
             + "".join(rows_html) + "</table>")
    text += "\nYou got a separate email for each change when it happened."
    manage = (f'<a href="{html.escape(SITE_URL)}" style="color:#0B5CAD">Open your dashboard</a> &nbsp;|&nbsp; ' if SITE_URL else "")
    html_body = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light only"><title>{html.escape(subject)}</title></head>
<body style="margin:0;padding:0;background:#F6F8FA">
<div style="display:none;max-height:0;overflow:hidden">{html.escape(intro)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F6F8FA">
<tr><td align="center" style="padding:20px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;font-family:{EMAIL_FONT};color:#1F2328">
<tr><td style="padding:0 0 12px;font-size:15px;font-weight:600">Fayetteville Property Updates
 <span style="float:right;font-weight:400;font-size:13px;color:#59636E">{month} summary</span></td></tr>
<tr><td style="padding:0 0 10px;font-size:13px;color:#59636E">{html.escape(intro)}</td></tr>
<tr><td>{table}</td></tr>
<tr><td style="padding:4px 0 0;font-size:12px;line-height:18px;color:#59636E">
 {manage}<a href="{BASE_URL}#/home" style="color:#0B5CAD">Civic Access portal</a><br>
 You got a separate email for each change when it happened. Not affiliated with the City of Fayetteville.
 Turn off this monthly email on your dashboard.
</td></tr>
</table></td></tr></table></body></html>"""
    return subject, text, html_body


def sample_summary(now):
    """Made-up addresses for previews and test emails."""
    ago = lambda d: (now - timedelta(days=d)).isoformat()
    return [
        {"address": "113 W MOUNTAIN ST", "last_records": [{}] * 216, "last_changed_at": ago(2), "change_log": [
            {"changed_at": ago(2), "summary": "CHANGED: Permit | BLDC-2026-001234 | Commercial Alteration [Issued]\n    CaseStatus: 'In Review' -> 'Issued'"},
            {"changed_at": ago(9), "summary": "NEW: Inspection | INSP-038932-2026 | Building Final [Scheduled]"}]},
        {"address": "2510 N COLLEGE AVE", "last_records": [{}] * 8, "last_changed_at": ago(17), "change_log": [
            {"changed_at": ago(17), "summary": "NEW: Code case | CVZD-2026-000412 | Zoning/Development [Open]"}]},
        {"address": "431 N WILLOW AVE", "last_records": [{}] * 3, "last_changed_at": ago(140), "change_log": []},
        {"address": "15 S BLOCK AVE", "last_records": [{}] * 66, "last_changed_at": None, "change_log": []},
    ]


def send_monthly(rows, now, dry_run):
    per_person = defaultdict(list)       # email -> [row]
    for row in rows:
        for p in subscribers(row):
            if p.get("monthly_digest", True):
                per_person[p["email"]].append(row)
    for email, my_rows in per_person.items():
        subject, text, html_body = build_summary_email(my_rows, now)
        send_email(email, subject, text, dry_run, html_body=html_body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--monthly", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--dump", metavar="ADDRESS")
    ap.add_argument("--test-email", metavar="EMAIL", help="send a sample update email with made-up changes")
    ap.add_argument("--preview-email", metavar="FILE", help="write the sample update email's HTML to a file")
    ap.add_argument("--test-summary", metavar="EMAIL", help="send a sample monthly summary with made-up addresses")
    ap.add_argument("--preview-summary", metavar="FILE", help="write the sample monthly summary's HTML to a file")
    args = ap.parse_args()

    if args.test_summary or args.preview_summary:
        now = datetime.now(timezone.utc)
        subject, text, html_body = build_summary_email(sample_summary(now), now)
        if args.preview_summary:
            open(args.preview_summary, "w").write(html_body)
            print(f"Wrote {args.preview_summary}\nSubject: {subject}\n\n{text}")
        if args.test_summary:
            send_email(args.test_summary, "[Sample] " + subject, "This is a sample with made-up addresses.\n\n" + text,
                       html_body=html_body)
            print(f"Sent sample to {args.test_summary}" if SMTP_HOST else "SMTP not configured; printed instead.")
        return

    if args.test_email or args.preview_email:
        subject, text, html_body = build_alert_email(sample_alert(datetime.now(timezone.utc)),
                                                     datetime.now(timezone.utc))
        if args.preview_email:
            open(args.preview_email, "w").write(html_body)
            print(f"Wrote {args.preview_email}\nSubject: {subject}\n\n{text}")
        if args.test_email:
            send_email(args.test_email, "[Sample] " + subject, "This is a sample with made-up changes.\n\n" + text,
                       html_body=html_body)
            print(f"Sent sample to {args.test_email}" if SMTP_HOST else "SMTP not configured; printed instead.")
        return

    if args.dump:
        recs = fetch_records(args.dump.upper())
        print(json.dumps(recs, indent=2))
        print(f"\n{len(recs)} record(s)", file=sys.stderr)
        return

    if not (SUPABASE_URL and SUPABASE_KEY):
        sys.exit("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set")

    now = datetime.now(timezone.utc)
    rows = load_watchlist()
    print(f"{len(rows)} watched address(es)")

    alerts, errors = run_check(rows, now, args.dry_run)
    send_alerts(alerts, now, args.dry_run)

    if args.monthly:
        send_monthly(load_watchlist() if not args.dry_run else rows, now, args.dry_run)

    if errors:
        print("\nERRORS:\n" + "\n".join(errors), file=sys.stderr)
        sys.exit(1)   # marks the GitHub run as failed, so GitHub emails you (the owner)


if __name__ == "__main__":
    main()
