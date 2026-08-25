"""Read-only ledger reconciliation. Never writes accounts.balance or ledger_entries."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.banking.models import Account
from apps.ledger.models import LedgerEntry, ReconciliationMismatch, ReconciliationRun
from apps.transactions.models import Transaction
from domain.money import ZERO, money, money_str
from services.events import queue_event

DEBIT = "DEBIT"
CREDIT = "CREDIT"


@dataclass(frozen=True)
class Finding:
    kind: str
    account_id: str | None
    transaction_id: str | None
    expected: dict
    actual: dict


def collect_findings() -> tuple[int, list[Finding]]:
    """Scan MySQL authority tables. No money writes."""
    findings: list[Finding] = []
    by_tx: dict[str, list[LedgerEntry]] = defaultdict(list)
    computed: dict[str, Decimal] = defaultdict(lambda: ZERO)

    for entry in LedgerEntry.objects.iterator():
        by_tx[str(entry.transaction_id)].append(entry)
        if entry.direction == CREDIT:
            computed[str(entry.account_id)] = money(computed[str(entry.account_id)]) + money(entry.amount)
        elif entry.direction == DEBIT:
            computed[str(entry.account_id)] = money(computed[str(entry.account_id)]) - money(entry.amount)

    tx_ids: set[str] = set()
    for tx in Transaction.objects.iterator():
        tx_id = str(tx.id)
        tx_ids.add(tx_id)
        legs = by_tx.get(tx_id, [])
        findings.extend(_tx_findings(tx, legs))

    for tx_id, legs in by_tx.items():
        if tx_id not in tx_ids:
            findings.append(
                Finding(
                    kind="UNPAIRED",
                    account_id=str(legs[0].account_id) if legs else None,
                    transaction_id=None,
                    expected={"transaction": "POSTED header"},
                    actual={"ledger_lines": len(legs), "orphan": True},
                )
            )

    accounts = list(Account.objects.all())
    for account in accounts:
        acc_id = str(account.id)
        cached = money(account.balance)
        calc = money(computed.get(acc_id, ZERO))
        if cached != calc:
            findings.append(
                Finding(
                    kind="BALANCE_DRIFT",
                    account_id=acc_id,
                    transaction_id=None,
                    expected={"balance": money_str(calc), "source": "sum(CREDIT)-sum(DEBIT)"},
                    actual={"balance": money_str(cached), "source": "accounts.balance"},
                )
            )
    return len(accounts), findings


def _tx_findings(tx: Transaction, legs: list[LedgerEntry]) -> list[Finding]:
    tx_id = str(tx.id)
    out: list[Finding] = []
    debits = [e for e in legs if e.direction == DEBIT]
    credits = [e for e in legs if e.direction == CREDIT]
    other = [e for e in legs if e.direction not in {DEBIT, CREDIT}]

    if not legs:
        out.append(
            Finding(
                kind="MISSING_LEDGER",
                account_id=str(tx.source_account_id),
                transaction_id=tx_id,
                expected={"debit_lines": 1, "credit_lines": 1, "amount": money_str(tx.amount)},
                actual={"lines": 0},
            )
        )
        return out

    if len(debits) > 1 or len(credits) > 1:
        out.append(
            Finding(
                kind="DUPLICATE",
                account_id=str(debits[0].account_id) if debits else str(credits[0].account_id),
                transaction_id=tx_id,
                expected={"debit_lines": 1, "credit_lines": 1},
                actual={"debit_lines": len(debits), "credit_lines": len(credits)},
            )
        )
    if other:
        out.append(
            Finding(
                kind="UNPAIRED",
                account_id=str(other[0].account_id),
                transaction_id=tx_id,
                expected={"direction": "DEBIT|CREDIT"},
                actual={"direction": other[0].direction},
            )
        )
    if len(debits) == 0 or len(credits) == 0:
        if legs:  # not the zero-line case
            out.append(
                Finding(
                    kind="UNPAIRED",
                    account_id=str(legs[0].account_id),
                    transaction_id=tx_id,
                    expected={"debit_lines": 1, "credit_lines": 1},
                    actual={"debit_lines": len(debits), "credit_lines": len(credits)},
                )
            )

    if len(debits) == 1 and len(credits) == 1:
        d_amt = money(debits[0].amount)
        c_amt = money(credits[0].amount)
        tx_amt = money(tx.amount)
        if d_amt != c_amt or d_amt != tx_amt:
            out.append(
                Finding(
                    kind="AMOUNT",
                    account_id=str(debits[0].account_id),
                    transaction_id=tx_id,
                    expected={
                        "debit": money_str(tx_amt),
                        "credit": money_str(tx_amt),
                        "transaction": money_str(tx_amt),
                    },
                    actual={
                        "debit": money_str(d_amt),
                        "credit": money_str(c_amt),
                    },
                )
            )
        if str(debits[0].account_id) == str(credits[0].account_id):
            out.append(
                Finding(
                    kind="UNPAIRED",
                    account_id=str(debits[0].account_id),
                    transaction_id=tx_id,
                    expected={"distinct_accounts": True},
                    actual={"account_id": str(debits[0].account_id)},
                )
            )
    return out


def public_run(run: ReconciliationRun, *, include_mismatches: bool = False) -> dict:
    body = {
        "id": str(run.id),
        "status": run.status,
        "accounts_checked": run.accounts_checked,
        "mismatch_count": run.mismatch_count,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "simulation": True,
    }
    if include_mismatches:
        rows = run.mismatches.all().order_by("created_at")[:500]
        body["mismatches"] = [public_mismatch(m) for m in rows]
    return body


def public_mismatch(row: ReconciliationMismatch) -> dict:
    return {
        "id": str(row.id),
        "kind": row.kind,
        "account_id": str(row.account_id) if row.account_id else None,
        "transaction_id": str(row.transaction_id) if row.transaction_id else None,
        "expected": row.expected_json,
        "actual": row.actual_json,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def reconcile() -> ReconciliationRun:
    """Persist a recon run. MUST NOT update balances or ledger lines (contract 3.8)."""
    run = ReconciliationRun.objects.create(status="RUNNING")
    try:
        accounts_checked, findings = collect_findings()
        with transaction.atomic():
            if findings:
                ReconciliationMismatch.objects.bulk_create(
                    [
                        ReconciliationMismatch(
                            run=run,
                            account_id=f.account_id,
                            transaction_id=f.transaction_id,
                            kind=f.kind,
                            expected_json=f.expected,
                            actual_json=f.actual,
                        )
                        for f in findings
                    ]
                )
            run.accounts_checked = accounts_checked
            run.mismatch_count = len(findings)
            run.status = "MISMATCH" if findings else "CLEAN"
            run.finished_at = timezone.now()
            run.save(update_fields=["accounts_checked", "mismatch_count", "status", "finished_at"])
        payload = {
            "run_id": str(run.id),
            "status": run.status,
            "accounts_checked": run.accounts_checked,
            "mismatch_count": run.mismatch_count,
            "kinds": sorted({f.kind for f in findings}),
            "severity": "CRITICAL" if findings else "INFO",
        }
        queue_event(
            "RECONCILIATION_COMPLETED",
            payload,
            aggregate_type="reconciliation",
            aggregate_id=str(run.id),
        )
        if findings:
            queue_event(
                "RECONCILIATION_MISMATCH",
                payload,
                aggregate_type="reconciliation",
                aggregate_id=str(run.id),
            )
        return run
    except Exception as exc:
        run.status = "ERROR"
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "finished_at"])
        queue_event(
            "RECONCILIATION_ERROR",
            {"run_id": str(run.id), "error": str(exc)[:500], "severity": "ERROR"},
            aggregate_type="reconciliation",
            aggregate_id=str(run.id),
        )
        raise


def list_runs(*, limit: int = 20, offset: int = 0) -> list[ReconciliationRun]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    return list(ReconciliationRun.objects.order_by("-started_at")[offset : offset + limit])


def get_run(run_id: str) -> ReconciliationRun:
    from domain.errors import DomainError, ErrorCode

    try:
        return ReconciliationRun.objects.prefetch_related("mismatches").get(pk=run_id)
    except ReconciliationRun.DoesNotExist as exc:
        raise DomainError(ErrorCode.NOT_FOUND, "Not found.") from exc
