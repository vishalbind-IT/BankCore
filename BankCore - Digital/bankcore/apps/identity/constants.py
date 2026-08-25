"""Stable RBAC catalog (Architecture Contract §13)."""

ROLE_CUSTOMER = "customer"
ROLE_EMPLOYEE = "employee"
ROLE_ADMIN = "admin"

ROLE_IDS = {
    ROLE_CUSTOMER: "00000000-0000-4000-8000-000000000001",
    ROLE_EMPLOYEE: "00000000-0000-4000-8000-000000000002",
    ROLE_ADMIN: "00000000-0000-4000-8000-000000000003",
}

PERMISSIONS: list[tuple[str, str, str]] = [
    ("00000000-0000-4000-8100-000000000001", "identity.user.read", "Read user records"),
    ("00000000-0000-4000-8100-000000000002", "identity.role.manage", "Manage roles and grants"),
    ("00000000-0000-4000-8100-000000000003", "customers.profile.read_own", "Read own customer profile"),
    ("00000000-0000-4000-8100-000000000004", "customers.profile.read_any", "Read any customer profile"),
    ("00000000-0000-4000-8100-000000000005", "customers.kyc.submit", "Submit KYC"),
    ("00000000-0000-4000-8100-000000000006", "customers.kyc.review", "Review KYC"),
    ("00000000-0000-4000-8100-000000000007", "banking.account.read_own", "Read own accounts"),
    ("00000000-0000-4000-8100-000000000008", "banking.account.read_any", "Read any account"),
    ("00000000-0000-4000-8100-000000000009", "banking.account.open", "Open an account"),
    ("00000000-0000-4000-8100-00000000000a", "banking.account.freeze", "Freeze an account"),
    ("00000000-0000-4000-8100-00000000000b", "banking.account.fund", "Simulated deposit"),
    ("00000000-0000-4000-8100-00000000000c", "banking.account.close", "Close a zero-balance account"),
    ("00000000-0000-4000-8100-00000000000d", "payments.send", "Send UPI-style payment"),
    ("00000000-0000-4000-8100-00000000000e", "payments.collect", "Create/accept collect"),
    ("00000000-0000-4000-8100-00000000000f", "payments.refund", "Refund a payment"),
    ("00000000-0000-4000-8100-000000000010", "payments.reverse", "Reverse a payment"),
    ("00000000-0000-4000-8100-000000000011", "ledger.read_own", "Read own statement"),
    ("00000000-0000-4000-8100-000000000012", "ledger.read_any", "Read any ledger"),
    ("00000000-0000-4000-8100-000000000013", "risk.review", "Review risk flags"),
    ("00000000-0000-4000-8100-000000000014", "reports.read", "Read staff reports"),
    ("00000000-0000-4000-8100-000000000015", "notifications.read_own", "Read own inbox"),
]

CUSTOMER_PERMS = {
    "customers.profile.read_own",
    "customers.kyc.submit",
    "banking.account.read_own",
    "banking.account.open",
    "payments.send",
    "payments.collect",
    "payments.refund",
    "ledger.read_own",
    "notifications.read_own",
}

EMPLOYEE_PERMS = CUSTOMER_PERMS | {
    "identity.user.read",
    "customers.profile.read_any",
    "customers.kyc.review",
    "banking.account.read_any",
    "banking.account.freeze",
    "banking.account.fund",
    "banking.account.close",
    "payments.reverse",
    "ledger.read_any",
    "risk.review",
    "reports.read",
}

PERM_USER_READ = "identity.user.read"
PERM_ROLE_MANAGE = "identity.role.manage"
PERM_PROFILE_OWN = "customers.profile.read_own"
PERM_PROFILE_ANY = "customers.profile.read_any"
PERM_KYC_SUBMIT = "customers.kyc.submit"
PERM_KYC_REVIEW = "customers.kyc.review"
PERM_ACCOUNT_OWN = "banking.account.read_own"
PERM_ACCOUNT_ANY = "banking.account.read_any"
PERM_ACCOUNT_OPEN = "banking.account.open"
PERM_ACCOUNT_FREEZE = "banking.account.freeze"
PERM_ACCOUNT_CLOSE = "banking.account.close"
PERM_ACCOUNT_FUND = "banking.account.fund"
PERM_PAYMENTS_SEND = "payments.send"
PERM_PAYMENTS_COLLECT = "payments.collect"
PERM_PAYMENTS_REFUND = "payments.refund"
PERM_PAYMENTS_REVERSE = "payments.reverse"
PERM_LEDGER_OWN = "ledger.read_own"
PERM_LEDGER_ANY = "ledger.read_any"
PERM_REPORTS_READ = "reports.read"
PERM_NOTIF_OWN = "notifications.read_own"
PERM_RISK_REVIEW = "risk.review"
