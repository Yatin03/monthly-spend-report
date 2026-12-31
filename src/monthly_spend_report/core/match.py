"""Transfers: a bank debit paying a card, or moving money between own accounts.

Only money leaving a bank account can be a transfer leg. A card purchase is never
one, even when its amount equals a salary credit. Both descriptions must also read like
a transfer, so a shop debit never pairs with an equal refund. A pair is linked only when it
is unique in both directions. Ties are left unlinked so you can decide.
"""

from __future__ import annotations

from collections import defaultdict

from monthly_spend_report.core.classify import can_arrive_as_transfer, can_leave_as_transfer
from monthly_spend_report.core.types import AccountKind, Txn

WINDOW_DAYS = 3


def find_transfer_pairs(txns: list[Txn], kinds: dict[str, AccountKind]) -> list[tuple[Txn, Txn]]:
    """Return (outflow, inflow) pairs of unlinked legs that match exactly one another."""
    outs = [
        t
        for t in txns
        if t.amount < 0
        and kinds.get(t.account) == AccountKind.BANK
        and can_leave_as_transfer(t.description)
    ]
    ins = [
        t for t in txns if t.amount > 0 and can_arrive_as_transfer(t.description, kinds[t.account])
    ]

    out_candidates: dict[int, list[Txn]] = defaultdict(list)
    in_candidates: dict[int, list[Txn]] = defaultdict(list)
    for o in outs:
        for i in ins:
            if i.account == o.account or i.amount != -o.amount or i.currency != o.currency:
                continue
            if abs((i.txn_date - o.txn_date).days) > WINDOW_DAYS:
                continue
            out_candidates[id(o)].append(i)
            in_candidates[id(i)].append(o)

    pairs: list[tuple[Txn, Txn]] = []
    for o in outs:
        cands = out_candidates.get(id(o), [])
        if len(cands) != 1:
            continue
        i = cands[0]
        if len(in_candidates[id(i)]) == 1:
            pairs.append((o, i))
    return pairs
