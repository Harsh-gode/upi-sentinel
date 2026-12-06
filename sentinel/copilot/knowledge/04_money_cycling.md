# Playbook: Money Cycling (Round-Tripping)

> Illustrative internal playbook written for the UPI Sentinel project. Not an official bank or regulator document.

## What it looks like
A small group of colluding accounts passes roughly the same amount around a loop - A pays B, B pays C, C pays A - often several times. The goal is to fake business turnover (to qualify for loans or credit limits), to farm cashback or rewards, or to make laundered money look like trade.

Typical signals:
- a directed cycle of payments between three to five accounts
- each hop is a large round-ish amount, slightly lower than the previous one
- notes that look like trade ("invoice 4521", "goods payment", "trade settlement") with no matching business activity
- no outside victims: the money mostly stays inside the group

UPI Sentinel labels these rings `money_cycling` when it finds directed loops and no victim payments.

## Immediate actions
1. Do not necessarily block - cycling is often a credit or rewards abuse rather than theft. Flag the accounts and suspend rewards and credit-limit increases.
2. Pull the full loop history: number of rounds, total turnover generated, time between hops.
3. Check whether any account in the loop has a pending loan or limit-enhancement application that relied on this turnover.
4. If the loop is fed by outside fraud proceeds, treat the group as a mule network instead.
5. Report to the anti-money-laundering team for a suspicious transaction report decision.
