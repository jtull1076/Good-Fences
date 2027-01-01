#!/usr/bin/env python3
"""
Fayetteville property watch - checker.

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
import json
import os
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
# Copied from the portal's search request (Dec 2026). "Keyword" is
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
# Record types seen in Fayetteville's results (others show as "Module N").
MODULE_NAMES = {2: "Permit", 4: "Inspection", 8: "License"}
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


def diff(old, new):
    changes = []
    for key, rec in new.items():
        if key not in old:
            changes.append(f"NEW: {describe(rec)}")
            continue
        a, b = flatten(old[key]), flatten(rec)
        fields = [f"    {f}: {a.get(f)!r} -> {b.get(f)!r}"
                  for f in sorted(set(a) | set(b)) if a.get(f) != b.get(f)]
        if fields:
            changes.append(f"CHANGED: {describe(rec)}\n" + "\n".join(fields))
    for key, rec in old.items():
        if key not in new:
            changes.append(f"NO LONGER LISTED: {describe(rec)}")
    return changes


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
                  "subscriptions(profiles(email,monthly_digest))",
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
def send_email(to, subject, body, dry_run=False):
    footer = "\n\n--\nManage your addresses: " + SITE_URL if SITE_URL else ""
    footer += f"\nCity portal: {BASE_URL}#/home"
    if dry_run or not SMTP_HOST:
        print(f"\n--- email to {to}: {subject}\n{body}{footer}\n")
        return
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, EMAIL_FROM, to
    msg.set_content(body + footer)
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

        changes = diff(old, new)
        print(f"{addr}: {len(records)} records, {len(changes)} change(s)")
        if not dry_run:
            save_result(row["id"], records, changed=bool(changes), now=now)
        if changes:
            if not dry_run:
                log_change(row["id"], "\n".join(changes), now)
            for p in subs:
                alerts[p["email"]].append((addr, changes))
    return alerts, errors


def send_alerts(alerts, now, dry_run):
    stamp = now.astimezone().strftime("%b %d, %Y")
    for email, items in alerts.items():
        n = len(items)
        subject = (f"Permit portal update: {items[0][0]}" if n == 1
                   else f"Permit portal updates for {n} of your addresses")
        body = f"Changes found in the Fayetteville Civic Access portal ({stamp}):\n"
        for addr, changes in items:
            body += f"\n== {addr} ==\n" + "\n\n".join(changes) + "\n"
        send_email(email, subject, body, dry_run)


def send_monthly(rows, now, dry_run):
    since = now - timedelta(days=31)
    per_person = defaultdict(list)       # email -> [row]
    for row in rows:
        for p in subscribers(row):
            if p.get("monthly_digest", True):
                per_person[p["email"]].append(row)

    for email, my_rows in per_person.items():
        lines, any_change = [], False
        for row in my_rows:
            changed = row.get("last_changed_at")
            if changed and datetime.fromisoformat(changed) >= since:
                any_change = True
                when = datetime.fromisoformat(changed).astimezone().strftime("%b %d")
                lines.append(f"- {row['address']}: changed (latest {when})")
            else:
                n = len(row.get("last_records") or [])
                lines.append(f"- {row['address']}: no changes ({n} record(s) on file)")
        month = (now - timedelta(days=1)).astimezone().strftime("%B")
        subject = (f"Property watch {month} summary: "
                   + ("updates this month" if any_change else "no changes"))
        body = (f"Monthly summary for the {len(my_rows)} address(es) you're watching:\n\n"
                + "\n".join(lines)
                + "\n\nYou got a separate email for each change when it happened.")
        send_email(email, subject, body, dry_run)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--monthly", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--dump", metavar="ADDRESS")
    args = ap.parse_args()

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
