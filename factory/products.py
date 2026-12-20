"""Product catalog: which products the factory knows how to build from hand-written, reviewed sources."""
import uuid

PRD_EXPENSES = """# PRD: Pocket Expenses (SYNTHETIC DEMO, demand not validated)
Problem: logging small cash spends is slow and totals are error-prone (synthetic evidence).
Scope (one workflow): add an expense (amount, category, date, note), see totals by category and month, export CSV.
Out of scope: login, cloud sync, bank access, ads, payments, notifications.
Acceptance criteria:
1. Amounts are validated (>0, max 2 decimals) and stored as integer paise.
2. Data persists across reloads in local storage and survives corrupt storage without crashing.
3. Month filter and category totals are exact.
4. CSV export escapes quotes and blocks spreadsheet formula injection.
5. No network calls, no secrets, no third-party scripts; all inputs have labels.
6. User can delete one expense or all data.
"""
PRD_INVOICES = """# PRD: Weekly Invoice Checklist (SYNTHETIC DEMO, demand not validated)
Problem: freelancers who invoice weekly miss steps when rushed (synthetic evidence).
Scope (one workflow): create a checklist template, start this week's run from it, tick items, see completion, export the run as CSV.
Out of scope: login, cloud sync, invoice generation, payments, client data, notifications.
Acceptance criteria:
1. Templates reject empty or duplicate item names and cap at 30 items.
2. Starting a run copies the template; later template edits do not change past runs.
3. Completion is an exact integer percentage (done*100/total, floored); an empty run is 'unknown', not 100%.
4. Data persists in local storage and survives corrupt storage without crashing.
5. CSV export escapes quotes and blocks spreadsheet formula injection.
6. No network calls, no secrets, no third-party scripts; all inputs have labels.
"""

CATALOG = {
    "pocket-expenses": {"name": "Pocket Expenses", "src": "expense_tracker", "tests": "expense_tests", "prd": PRD_EXPENSES,
                        "core_global": "ExpenseCore", "accent": "#1b6b5a", "tagline": "Log small cash spends in seconds. Offline."},
    "invoice-checklist": {"name": "Weekly Invoice Checklist", "src": "invoice_checklist", "tests": "invoice_tests", "prd": PRD_INVOICES,
                          "core_global": "InvoiceCore", "accent": "#3b4fa0", "tagline": "Never miss a step in your weekly billing routine."},
    "pill-tracker": {"name": "Daily Medicine Tracker", "src": None, "tests": None, "prd": None,
                     "core_global": None, "accent": "#a03b55", "tagline": ""},
}


def identity(slug, version="0.1.0-mock"):
    c = CATALOG[slug]
    return {"slug": slug, "name": c["name"], "product_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "factory-mock/" + slug)),
            "package_id": "dev.factory.mock." + slug.replace("-", "_"), "version": version, "buildable": c["src"] is not None}


def _sub(id_, v): return "document.getElementById('%s').value=%s;" % (id_, v)

SUBMIT = "document.getElementById('form').dispatchEvent(new Event('submit',{cancelable:true}));"
SCROLL = "document.getElementById('%s').scrollIntoView();"
TOP = "window.scrollTo(0,0);"

VIDEO = {
    "pocket-expenses": [
        (TOP + "1", "Log a cash spend in seconds", 4),
        (_sub("amount", "'120.50'") + _sub("note", "'lunch'") + SUBMIT + TOP + "1", "Add an expense and totals update instantly", 5),
        (_sub("amount", "'45'") + _sub("category", "'Transport'") + SUBMIT + (SCROLL % "sum-h") + "1", "See totals by category", 5),
        ("document.getElementById('export').click();" + (SCROLL % "export-out") + "1", "Export CSV. Your data stays on your device", 5),
        (TOP + "1", "Works offline. No account. No sign-up.", 5),
    ],
    "invoice-checklist": [
        (_sub("template", "'Attach timesheet\\nCheck PO number\\nSend invoice\\nLog in ledger'") + "document.getElementById('save-template').click();" + TOP + "1", "Turn your weekly billing routine into a checklist", 4),
        (_sub("run-date", "'2026-12-04'") + "document.getElementById('start-run').click();" + (SCROLL % "run-h") + "1", "Start this week's run from your template", 5),
        ("document.getElementById('it0').click();document.getElementById('it1').click();" + (SCROLL % "run-h") + "1", "Tick items off and see exact completion", 5),
        ("document.getElementById('export').click();" + (SCROLL % "export-out") + "1", "Export the run as CSV", 5),
        (TOP + "1", "Works offline. No account. Your data stays on your device.", 5),
    ],
}
