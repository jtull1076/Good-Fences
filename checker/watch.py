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
    python watch.py --test-email you@example.com   # send a sample update email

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
 "LicenseCriteria": {"LicenseNumber": null, "LicenseTypeId": null, "LicenseClassId": null, "LicenseStatusId": null, "BusinessStatusId": null, "ApplicationDateFrom": null, "ApplicationDateTo": null, "IssueDateFrom": null, "IssueDateTo": null, "ExpirationDateFrom": null, "ExpirationDateTo": null, "SearchMainAddress": false, "CompanyTypeId": null, "CompanyName": null, "BusinessTypeId": null, "Description": null, "CompanyOpenedDateFrom": null, "CompanyOpenedDateTo": null, "CompanyClosedDateFrom": null,
