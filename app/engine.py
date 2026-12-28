"""Three-way reconciliation engine.

Inputs: invoices (sales ledger), payments (collections export) and bank
statement lines. Output: the matches it is confident about, plus one finding
per discrepancy with a plain reason and a recommended action.

The engine is deliberately rule-based and explainable. Every rule has a name, a
confidence and a documented order, because an accountant has to be able to
defend each classification to an auditor.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from itertools import combinations
from typing import Sequence

from .models import BankTxn, Finding, Invoice, Match, Payment, Result
from .normalize import canonical_invoice_no, is_fee_like, name_similarity, norm_ref

EXACT_DATE_WINDOW = 7      # days between payment date and bank value date
TIMING_DATE_WINDOW = 30    # wider window, only used to label a timing difference
SPLIT_DATE_WINDOW = 3      # days a batched deposit may trail its payments
ROUNDING_TOLERANCE = 5     # cents we are willing to call a rounding difference
MAX_SPLIT_LEGS = 3         # legs we try when explaining one deposit
MAX_LEGS_EXAMINED = 80     # candidate payments examined per deposit (bounds the search)
FUZZY_NAME_FLOOR = 0.5     # name similarity needed for a reference-less match

SEVERITY: dict[str, str] = {
    "duplicate_payment": "high",
    "unidentified_receipt": "high",
    "payment_not_on_statement": "high",
    "invoice_not_found": "high",
    "unidentified_debit": "high",
    "missing_payment": "medium",
    "duplicate_bank_entry": "medium",
    "unrecorded_bank_charge": "medium",
    "overpayment": "medium",
    "underpayment": "medium",
    "rounding": "low",
    "bank_fee": "low",
    "timing_difference": "low",
    "reference_missing": "low",
    "orphan_payment": "low",
    "batched_deposit": "info",
    "multi_invoice_receipt": "info",
}

TITLE: dict[str, str] = {
    "duplicate_payment": "Same invoice collected twice",
    "unidentified_receipt": "Money in the bank with no ledger entry",
    "payment_not_on_statement": "Payment recorded but not on the statement",
    "invoice_not_found": "Payment received for an invoice that is not in the ledger",
    "unidentified_debit": "Bank debit with no ledger entry",
    "missing_payment": "Invoice past due with no payment",
    "duplicate_bank_entry": "The statement shows the same line twice",
    "unrecorded_bank_charge": "Bank charge not recorded in the ledger",
    "overpayment": "Customer paid more than the invoice",
    "underpayment": "Customer paid less than the invoice",
    "rounding": "Difference of a few cents",
    "bank_fee": "Payment provider fee deducted before deposit",
    "timing_difference": "Payment and deposit are far apart in time",
    "reference_missing": "Amount matches an invoice but the reference is missing",
    "orphan_payment": "Payment record with no invoice and no deposit",
    "batched_deposit": "Several payments settled in one bank deposit",
    "multi_invoice_receipt": "One deposit covers several invoices",
}


def money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(int(cents))
    return f"{sign}{cents // 100:,}.{cents % 100:02d}"


class _Book:
    """Mutable working set for one reconciliation run."""

    def __init__(self, invoices: Sequence[Invoice], payments: Sequence[Payment],
                 bank_txns: Sequence[BankTxn]) -> None:
        self.invoices = sorted(invoices, key=lambda i: (i.issue_date, i.id))
        self.payments = sorted(payments, key=lambda p: (p.paid_date, p.id))
        self.bank = sorted(bank_txns, key=lambda b: (b.txn_date, b.id))
        self.inv_by_id = {i.id: i for i in self.invoices}
        self.pay_by_id = {p.id: p for p in self.payments}
        self.bank_by_id = {b.id: b for b in self.bank}
        self.bank_by_amount: dict[int, list[BankTxn]] = defaultdict(list)
        for txn in self.bank:
            self.bank_by_amount[txn.amount_cents].append(txn)
        self.inv_by_ref: dict[str, list[Invoice]] = defaultdict(list)
        for inv in self.invoices:
            ref = canonical_invoice_no(inv.invoice_no)
            if ref:
                self.inv_by_ref[ref].append(inv)
        self.used_inv: set[str] = set()
        self.used_pay: set[str] = set()
        self.used_bank: set[str] = set()
        self.matches: list[Match] = []
        self.findings: list[Finding] = []
        self.pay_invoice: dict[str, str] = {}
        self.deferred: list[Payment] = []

    def _finding(self, type_: str, amount_cents: int, reason: str, action: str, *,
                 bank: BankTxn | None = None, payment: Payment | None = None,
                 invoice: Invoice | None = None, anchor: str = "",
                 evidence: dict | None = None) -> Finding:
        finding = Finding(
            key=f"{type_}:{anchor}" if anchor else f"{type_}:{len(self.findings)}",
            type=type_,
            severity=SEVERITY[type_],
            amount_cents=int(amount_cents),
            title=TITLE[type_],
            reason=reason,
            action=action,
            bank_txn_id=bank.id if bank else None,
            payment_id=payment.id if payment else None,
            invoice_id=invoice.id if invoice else None,
            evidence=evidence or {},
        )
        self.findings.append(finding)
        return finding

    def _match(self, *, bank: BankTxn | None, payment: Payment | None,
               invoice: Invoice | None, amount_cents: int, match_type: str,
               confidence: float, note: str = "") -> Match:
        match = Match(
            bank_txn_id=bank.id if bank else None,
            payment_id=payment.id if payment else None,
            invoice_id=invoice.id if invoice else None,
            amount_cents=int(amount_cents),
            match_type=match_type,
            confidence=confidence,
            note=note,
        )
        self.matches.append(match)
        if payment and invoice:
            self.pay_invoice[payment.id] = invoice.id
        if bank:
            self.used_bank.add(bank.id)
        if payment:
            self.used_pay.add(payment.id)
        if invoice:
            self.used_inv.add(invoice.id)
        return match

    def _invoice_for(self, payment: Payment) -> Invoice | None:
        ref = canonical_invoice_no(payment.invoice_no)
        if not ref:
            return None
        for inv in self.inv_by_ref.get(ref, []):
            if inv.id not in self.used_inv:
                return inv
        return None

    def _pick_bank(self, payment: Payment, amount_cents: int,
                   window_days: int) -> BankTxn | None:
        """Best unused bank credit for a payment: reference hit, then nearest date."""
        ref = canonical_invoice_no(payment.invoice_no)
        if amount_cents <= 0:
            return None
        candidates = [
            b for b in self.bank_by_amount.get(amount_cents, ())
            if b.id not in self.used_bank
            and abs((b.txn_date - payment.paid_date).days) <= window_days
        ]
        if not candidates:
            return None

        def score(b: BankTxn) -> tuple:
            ref_hit = 0 if (ref and canonical_invoice_no(b.reference) == ref) else 1
            return (ref_hit, abs((b.txn_date - payment.paid_date).days), b.id)

        return sorted(candidates, key=score)[0]

    def _pick_bank_short(self, payment: Payment, window_days: int) -> BankTxn | None:
        """A credit that is short of the payment by a recorded fee or a few cents."""
        tolerance = max(payment.fee_cents, ROUNDING_TOLERANCE)
        ref = canonical_invoice_no(payment.invoice_no)
        candidates: list[BankTxn] = []
        for amount in range(max(1, payment.amount_cents - tolerance), payment.amount_cents):
            for b in self.bank_by_amount.get(amount, ()):
                if b.id in self.used_bank:
                    continue
                if abs((b.txn_date - payment.paid_date).days) <= window_days:
                    candidates.append(b)
        if not candidates:
            return None

        def score(b: BankTxn) -> tuple:
            ref_hit = 0 if (ref and canonical_invoice_no(b.reference) == ref) else 1
            return (ref_hit, abs((b.txn_date - payment.paid_date).days), b.id)

        return sorted(candidates, key=score)[0]

    # -- phase 1: one payment at a time ---------------------------------
    def match_payments(self) -> None:
        for payment in self.payments:
            if payment.id in self.used_pay:
                continue
            invoice = self._invoice_for(payment)
            bank = self._pick_bank(payment, payment.amount_cents, EXACT_DATE_WINDOW)
            late = False
            if bank is None:
                bank = self._pick_bank(payment, payment.amount_cents, TIMING_DATE_WINDOW)
                late = bank is not None
            if bank is None:
                # a fee or a rounded amount hides the credit behind a smaller figure
                bank = self._pick_bank_short(payment, EXACT_DATE_WINDOW)
                late = False

            if bank and invoice:
                self._match_with_invoice(payment, invoice, bank, late)
            elif bank and not invoice:
                if canonical_invoice_no(payment.invoice_no) in self.inv_by_ref:
                    self._match_bank_only(payment, bank, invoice_already_settled=True)
                else:
                    self._match_bank_only(payment, bank)
            elif invoice and not bank:
                # the deposit may be part of a batched payout: decide after the
                # statement has been explained, not before
                self.deferred.append(payment)
            else:
                self._finding(
                    "orphan_payment", payment.amount_cents,
                    f"Payment {payment.payment_ref} for {money(payment.amount_cents)} "
                    f"from {payment.payer} on {payment.paid_date.isoformat()} has no "
                    "invoice reference the ledger knows and no matching bank deposit.",
                    "Trace the receipt to a customer account, or refund it if it cannot be identified.",
                    payment=payment, anchor=payment.payment_ref,
                )

    def _match_with_invoice(self, payment: Payment, invoice: Invoice,
                            bank: BankTxn, late: bool) -> None:
        bank_delta = payment.amount_cents - bank.amount_cents
        invoice_delta = payment.amount_cents - invoice.amount_cents
        exact = bank_delta == 0 and invoice_delta == 0 and not late
        self._match(
            bank=bank, payment=payment, invoice=invoice,
            amount_cents=payment.amount_cents,
            match_type="exact" if exact else "two_way",
            confidence=1.0 if exact else 0.9,
            note="" if exact else "matched on reference with an amount or date difference",
        )
        anchor = invoice.invoice_no
        if invoice_delta > 0:
            self._finding(
                "overpayment", invoice_delta,
                f"{invoice.invoice_no} is for {money(invoice.amount_cents)} but "
                f"{money(payment.amount_cents)} was collected on {payment.paid_date.isoformat()}, "
                f"{money(invoice_delta)} more than invoiced.",
                "Apply the excess to another open invoice for the same customer, or issue a credit note and refund it.",
                bank=bank, payment=payment, invoice=invoice, anchor=anchor,
                evidence={"invoice_no": invoice.invoice_no, "payment_ref": payment.payment_ref},
            )
        elif invoice_delta < 0:
            self._finding(
                "underpayment", -invoice_delta,
                f"{invoice.invoice_no} is for {money(invoice.amount_cents)} but only "
                f"{money(payment.amount_cents)} was collected, leaving {money(-invoice_delta)} open.",
                "Check for a short payment or an unrecorded discount, then invoice the balance or write it off.",
                bank=bank, payment=payment, invoice=invoice, anchor=anchor,
                evidence={"invoice_no": invoice.invoice_no, "payment_ref": payment.payment_ref},
            )
        if bank_delta > 0:
            fee_type = "bank_fee"
            if payment.fee_cents and bank_delta == payment.fee_cents:
                reason = (
                    f"The payment was collected at {money(payment.amount_cents)} but the bank "
                    f"credited {money(bank.amount_cents)}: the provider kept a "
                    f"{money(bank_delta)} fee that is recorded on the payment."
                )
                action = (
                    "Post the fee to bank charges and clear the invoice in full, so the "
                    "customer balance is not left short by the fee."
                )
            elif bank_delta <= ROUNDING_TOLERANCE:
                fee_type = "rounding"
                reason = (
                    f"The bank credited {money(bank.amount_cents)} against a payment of "
                    f"{money(payment.amount_cents)}: {money(bank_delta)} was rounded away when "
                    "it was settled."
                )
                action = "Write the difference off to a rounding account; it is below the 0.05 tolerance."
            else:
                reason = (
                    f"The bank credited {money(bank.amount_cents)} against a payment of "
                    f"{money(payment.amount_cents)}, {money(bank_delta)} short, and no fee is "
                    "recorded on the payment."
                )
                action = "Ask the provider for a fee breakdown, then post the difference to bank charges."
            self._finding(
                fee_type, bank_delta, reason, action,
                bank=bank, payment=payment, invoice=invoice, anchor=anchor,
                evidence={"payment_ref": payment.payment_ref, "recorded_fee_cents": payment.fee_cents},
            )
        if late:
            gap = abs((bank.txn_date - payment.paid_date).days)
            self._finding(
                "timing_difference", payment.amount_cents,
                f"{invoice.invoice_no} was paid on {payment.paid_date.isoformat()} but the "
                f"money reached the bank on {bank.txn_date.isoformat()}, {gap} days later.",
                "No adjustment if the money has cleared; check the cut-off if the period is closed.",
                bank=bank, payment=payment, invoice=invoice, anchor=anchor,
                evidence={"gap_days": gap},
            )

    def _match_bank_only(self, payment: Payment, bank: BankTxn,
                         invoice_already_settled: bool = False) -> None:
        self._match(
            bank=bank, payment=payment, invoice=None,
            amount_cents=payment.amount_cents, match_type="two_way", confidence=0.8,
            note=("payment and deposit agree, the invoice was already settled"
                  if invoice_already_settled
                  else "payment and deposit agree, the invoice is missing from the ledger"),
        )
        if invoice_already_settled:
            # the same invoice was settled by an earlier payment: a duplicate, which
            # the duplicate pass reports with both payment references
            ref = canonical_invoice_no(payment.invoice_no)
            for inv in self.inv_by_ref.get(ref or "", []):
                self.pay_invoice[payment.id] = inv.id
            return
        self._finding(
            "invoice_not_found", payment.amount_cents,
            f"{money(payment.amount_cents)} was collected from {payment.payer} on "
            f"{payment.paid_date.isoformat()} and is on the statement, but invoice "
            f"{payment.invoice_no or payment.payment_ref} does not exist in the sales ledger.",
            "Find the invoice (wrong period, deleted, or raised outside the system) and re-post it before closing.",
            bank=bank, payment=payment, anchor=payment.payment_ref,
            evidence={"invoice_no": payment.invoice_no, "payer": payment.payer},
        )

    def _match_invoice_only(self, payment: Payment, invoice: Invoice) -> None:
        self._match(
            bank=None, payment=payment, invoice=invoice,
            amount_cents=payment.amount_cents, match_type="two_way", confidence=0.75,
            note="collections export and ledger agree, the deposit is not on the statement",
        )
        self._finding(
            "payment_not_on_statement", payment.amount_cents,
            f"{invoice.invoice_no} is marked paid on {payment.paid_date.isoformat()} in the "
            "collections export, but no credit of that amount is on the bank statement.",
            "Treat it as a deposit in transit: confirm with the bank, and if it has not cleared within five days, chase the customer.",
            payment=payment, invoice=invoice, anchor=invoice.invoice_no,
            evidence={"payment_ref": payment.payment_ref, "paid_date": payment.paid_date.isoformat()},
        )

    # -- phase 2: explain what is left on the statement -----------------
    def match_leftovers(self, statement_end: date) -> None:
        self._fuzzy_reference_less()
        self._split_deposits()
        self._multi_invoice_deposits()
        self._deposits_in_transit()
        self._duplicate_bank_lines()
        self._unidentified_bank_lines()
        self._duplicate_payments()
        self._overdue_invoices(statement_end)

    def _deposits_in_transit(self) -> None:
        """Payments with no deposit on the statement, once every payout is explained."""
        for payment in self.deferred:
            if payment.id in self.used_pay:
                continue
            invoice = self._invoice_for(payment)
            if invoice is not None:
                self._match_invoice_only(payment, invoice)
                continue
            ref = canonical_invoice_no(payment.invoice_no)
            if ref and self.inv_by_ref.get(ref):
                invoice = self.inv_by_ref[ref][0]
                self.pay_invoice[payment.id] = invoice.id
                self._finding(
                    "payment_not_on_statement", payment.amount_cents,
                    f"{invoice.invoice_no} is marked paid on {payment.paid_date.isoformat()} in "
                    "the collections export, but no credit of that amount is on the bank statement.",
                    "Treat it as a deposit in transit: confirm with the bank, and if it has not cleared within five days, chase the customer.",
                    payment=payment, invoice=invoice, anchor=invoice.invoice_no,
                    evidence={"payment_ref": payment.payment_ref,
                              "paid_date": payment.paid_date.isoformat()},
                )
                continue
            self._finding(
                "orphan_payment", payment.amount_cents,
                f"Payment {payment.payment_ref} for {money(payment.amount_cents)} from "
                f"{payment.payer} on {payment.paid_date.isoformat()} has no invoice reference "
                "the ledger knows and no matching bank deposit.",
                "Trace the receipt to a customer account, or refund it if it cannot be identified.",
                payment=payment, anchor=payment.payment_ref,
            )

    def _fuzzy_reference_less(self) -> None:
        open_invoices = [i for i in self.invoices if i.id not in self.used_inv]
        if not open_invoices:
            return
        for bank in [b for b in self.bank if b.id not in self.used_bank and b.amount_cents > 0]:
            best: tuple[float, Invoice] | None = None
            for invoice in open_invoices:
                if invoice.id in self.used_inv or invoice.amount_cents != bank.amount_cents:
                    continue
                similarity = name_similarity(bank.description, invoice.customer)
                if similarity < FUZZY_NAME_FLOOR:
                    continue
                if best is None or similarity > best[0]:
                    best = (similarity, invoice)
            if best is None:
                continue
            similarity, invoice = best
            self._match(
                bank=bank, payment=None, invoice=invoice, amount_cents=bank.amount_cents,
                match_type="fuzzy", confidence=round(0.5 + similarity / 2, 2),
                note="amount and payer name match, reference missing",
            )
            self._finding(
                "reference_missing", bank.amount_cents,
                f"The statement line '{bank.description}' carries no invoice reference, but "
                f"{money(bank.amount_cents)} matches {invoice.invoice_no} exactly and the payer "
                f"name matches {invoice.customer}.",
                "Confirm the match with the customer, then record the invoice number against the receipt.",
                bank=bank, invoice=invoice, anchor=invoice.invoice_no,
                evidence={"similarity": round(similarity, 2), "description": bank.description},
            )

    def _split_deposits(self) -> None:
        open_payments = [p for p in self.payments if p.id not in self.used_pay]
        if not open_payments:
            return
        for bank in [b for b in self.bank if b.id not in self.used_bank and b.amount_cents > 0]:
            legs = sorted(
                (p for p in open_payments
                 if p.id not in self.used_pay
                 and abs((bank.txn_date - p.paid_date).days) <= SPLIT_DATE_WINDOW
                 and p.amount_cents <= bank.amount_cents),
                key=lambda p: (abs((bank.txn_date - p.paid_date).days), p.id),
            )[:MAX_LEGS_EXAMINED]
            found: tuple[Payment, ...] | None = None
            for size in range(2, MAX_SPLIT_LEGS + 1):
                for combo in combinations(legs, size):
                    if sum(p.amount_cents for p in combo) == bank.amount_cents:
                        found = combo
                        break
                if found:
                    break
            if not found:
                continue
            for leg in found:
                invoice = self._invoice_for(leg)
                self._match(
                    bank=bank, payment=leg, invoice=invoice, amount_cents=leg.amount_cents,
                    match_type="split", confidence=0.85,
                    note="one deposit settles several payments",
                )
            refs = ", ".join(p.payment_ref for p in found)
            self._finding(
                "batched_deposit", bank.amount_cents,
                f"One deposit of {money(bank.amount_cents)} on {bank.txn_date.isoformat()} is the "
                f"sum of {len(found)} payments ({refs}), so nothing matches it line for line.",
                "No adjustment needed: the deposit is fully explained. Keep the settlement report with the reconciliation.",
                bank=bank, anchor=bank.reference or bank.id,
                evidence={"payment_refs": [p.payment_ref for p in found]},
            )

    def _multi_invoice_deposits(self) -> None:
        open_invoices = [i for i in self.invoices if i.id not in self.used_inv]
        if not open_invoices:
            return
        for bank in [b for b in self.bank if b.id not in self.used_bank and b.amount_cents > 0]:
            by_customer: dict[str, list[Invoice]] = defaultdict(list)
            for invoice in open_invoices:
                if invoice.id in self.used_inv or invoice.amount_cents >= bank.amount_cents:
                    continue
                by_customer[invoice.customer].append(invoice)
            found: tuple[Invoice, ...] | None = None
            for _customer, group in by_customer.items():
                for size in range(2, MAX_SPLIT_LEGS + 1):
                    for combo in combinations(group, size):
                        if sum(i.amount_cents for i in combo) == bank.amount_cents:
                            found = combo
                            break
                    if found:
                        break
                if found:
                    break
            if not found:
                continue
            for invoice in found:
                self._match(
                    bank=bank, payment=None, invoice=invoice, amount_cents=invoice.amount_cents,
                    match_type="one_to_many", confidence=0.8,
                    note="one deposit covers several invoices",
                )
            numbers = ", ".join(i.invoice_no for i in found)
            self._finding(
                "multi_invoice_receipt", bank.amount_cents,
                f"A single deposit of {money(bank.amount_cents)} settles {len(found)} invoices "
                f"({numbers}) for {found[0].customer}.",
                "Allocate the receipt across the invoices in the ledger so each one closes cleanly.",
                bank=bank, anchor=bank.reference or bank.id,
                evidence={"invoice_nos": [i.invoice_no for i in found]},
            )

    def _duplicate_bank_lines(self) -> None:
        groups: dict[tuple, list[BankTxn]] = defaultdict(list)
        for bank in self.bank:
            groups[(bank.txn_date, bank.amount_cents, norm_ref(bank.description))].append(bank)
        for (txn_date, amount, _desc), group in groups.items():
            if len(group) < 2:
                continue
            for extra in group[1:]:
                if extra.id in self.used_bank:
                    continue
                self._finding(
                    "duplicate_bank_entry", abs(amount),
                    f"The statement shows {money(abs(amount))} on {txn_date.isoformat()} with the "
                    "same description twice. The ledger only has one such transaction.",
                    "Ask the bank to confirm before adjusting anything: a duplicated statement line is corrected by the bank, not the ledger.",
                    bank=extra, anchor=extra.reference or extra.id,
                    evidence={"description": extra.description, "reference": extra.reference,
                              "duplicate_of": group[0].id},
                )
                self.used_bank.add(extra.id)

    def _unidentified_bank_lines(self) -> None:
        for bank in [b for b in self.bank if b.id not in self.used_bank]:
            if bank.amount_cents > 0:
                self._finding(
                    "unidentified_receipt", bank.amount_cents,
                    f"{money(bank.amount_cents)} landed on {bank.txn_date.isoformat()} "
                    f"('{bank.description}') and nothing in the ledger or the collections export explains it.",
                    "Identify the payer from the bank's remittance advice; if it cannot be identified, post it to a suspense account and follow up.",
                    bank=bank, anchor=bank.id,
                    evidence={"description": bank.description, "reference": bank.reference},
                )
            elif is_fee_like(bank.description):
                self._finding(
                    "unrecorded_bank_charge", -bank.amount_cents,
                    f"The bank charged {money(-bank.amount_cents)} on {bank.txn_date.isoformat()} "
                    f"('{bank.description}') and there is no matching expense in the ledger.",
                    "Post the charge to bank charges for the period so the ledger cash balance matches the statement.",
                    bank=bank, anchor=bank.id,
                    evidence={"description": bank.description},
                )
            else:
                self._finding(
                    "unidentified_debit", -bank.amount_cents,
                    f"{money(-bank.amount_cents)} left the account on {bank.txn_date.isoformat()} "
                    f"('{bank.description}') with no matching entry in the ledger.",
                    "Get the debit advice from the bank, then post it to the right expense or supplier account.",
                    bank=bank, anchor=bank.id,
                    evidence={"description": bank.description},
                )
            self.used_bank.add(bank.id)

    def _duplicate_payments(self) -> None:
        seen: dict[tuple[str, int], Payment] = {}
        for payment in self.payments:
            invoice_id = self.pay_invoice.get(payment.id)
            if not invoice_id:
                continue
            key = (invoice_id, payment.amount_cents)
            first = seen.get(key)
            if first is None:
                seen[key] = payment
                continue
            invoice = self.inv_by_id[invoice_id]
            self._finding(
                "duplicate_payment", payment.amount_cents,
                f"{invoice.invoice_no} was collected twice at {money(payment.amount_cents)}: "
                f"{first.payment_ref} on {first.paid_date.isoformat()} and "
                f"{payment.payment_ref} on {payment.paid_date.isoformat()}.",
                "Confirm the second receipt with the customer, then refund it or hold it as a credit on account.",
                payment=payment, invoice=invoice, anchor=invoice.invoice_no,
                evidence={"first_payment_ref": first.payment_ref,
                          "duplicate_payment_ref": payment.payment_ref},
            )

    def _overdue_invoices(self, statement_end: date) -> None:
        for invoice in self.invoices:
            if invoice.id in self.used_inv:
                continue
            if invoice.due_date > statement_end:
                continue  # not due yet: nothing to explain at the statement date
            days_late = (statement_end - invoice.due_date).days
            self._finding(
                "missing_payment", invoice.amount_cents,
                f"{invoice.invoice_no} for {money(invoice.amount_cents)} from {invoice.customer} "
                f"was due on {invoice.due_date.isoformat()} and is still unpaid "
                f"({days_late} days past due at the statement date).",
                "Add it to the collections list and send a reminder; if it is disputed, hold it outside the reconciliation.",
                invoice=invoice, anchor=invoice.invoice_no,
                evidence={"days_late": days_late, "customer": invoice.customer},
            )


def reconcile(invoices: Sequence[Invoice], payments: Sequence[Payment],
              bank_txns: Sequence[BankTxn], statement_end: date | None = None) -> Result:
    """Run the full reconciliation and return matches, findings and a summary."""
    book = _Book(invoices, payments, bank_txns)
    book.match_payments()
    end = statement_end or max((b.txn_date for b in book.bank), default=date.today())
    book.match_leftovers(end)

    findings = sorted(
        book.findings,
        key=lambda f: ({"high": 0, "medium": 1, "low": 2, "info": 3}[f.severity],
                       -abs(f.amount_cents), f.type, f.key),
    )
    summary = _summarise(book, findings, end)
    return Result(matches=book.matches, findings=findings, summary=summary)


def _summarise(book: _Book, findings: Sequence[Finding], statement_end: date) -> dict:
    bank_total = sum(b.amount_cents for b in book.bank)
    bank_credits = sum(b.amount_cents for b in book.bank if b.amount_cents > 0)
    bank_debits = -sum(b.amount_cents for b in book.bank if b.amount_cents < 0)
    invoiced = sum(i.amount_cents for i in book.invoices)
    collected = sum(p.amount_cents for p in book.payments)
    fees = sum(p.fee_cents for p in book.payments)

    matched_bank = {m.bank_txn_id for m in book.matches if m.bank_txn_id}
    accounted_bank = matched_bank | {f.bank_txn_id for f in findings if f.bank_txn_id}
    unaccounted = [b for b in book.bank if b.id not in accounted_bank]

    by_type: dict[str, dict] = {}
    for finding in findings:
        row = by_type.setdefault(finding.type, {"type": finding.type, "severity": finding.severity,
                                                "count": 0, "amount_cents": 0})
        row["count"] += 1
        row["amount_cents"] += abs(finding.amount_cents)

    by_severity = {level: 0 for level in ("high", "medium", "low", "info")}
    for finding in findings:
        by_severity[finding.severity] += 1

    open_amount = sum(abs(f.amount_cents) for f in findings if f.severity in ("high", "medium"))
    three_way = [m for m in book.matches if m.bank_txn_id and m.payment_id and m.invoice_id]

    return {
        "statement_end": statement_end.isoformat(),
        "statement_start": min((b.txn_date for b in book.bank), default=statement_end).isoformat(),
        "counts": {
            "bank_lines": len(book.bank),
            "invoices": len(book.invoices),
            "payments": len(book.payments),
            "matches": len(book.matches),
            "three_way_matches": len(three_way),
            "matched_bank_lines": len(matched_bank),
            "unmatched_bank_lines": len(unaccounted),
            "discrepancies": len(findings),
        },
        "amounts_cents": {
            "bank_total": bank_total,
            "bank_credits": bank_credits,
            "bank_debits": bank_debits,
            "invoiced": invoiced,
            "collected": collected,
            "provider_fees": fees,
            "open_discrepancy": open_amount,
            "unaccounted_bank": sum(b.amount_cents for b in unaccounted),
            "cash_difference": bank_total - (collected - fees),
        },
        "match_rate_pct": round(100 * len(matched_bank) / len(book.bank), 1) if book.bank else 100.0,
        "by_type": sorted(by_type.values(), key=lambda r: (-r["count"], r["type"])),
        "by_severity": by_severity,
        "open_discrepancies": sum(1 for f in findings if f.severity in ("high", "medium")),
    }
