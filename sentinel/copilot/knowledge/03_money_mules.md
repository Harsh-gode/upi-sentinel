# Playbook: Money Mule Networks

> Illustrative internal playbook written for the UPI Sentinel project. Not an official bank or regulator document.

## What it looks like
Stolen money is first received by mule accounts - accounts opened or rented to move fraud proceeds. Mules forward the money within minutes or hours, often in chunks, sometimes through another mule ("layering"), and finally to a cash-out account where it is withdrawn or converted.

Roles in a ring (as detected by the UPI Sentinel graph engine):
- **Victim** - only sends suspicious money.
- **Mule** - receives suspicious money and forwards it on.
- **Cash-out** - final destination; receives from mules and rarely pays anyone.

Typical signals:
- young accounts receiving money from many unrelated payers in a short time
- "payee quickly forwards what it receives" - outgoing amount close to incoming amount
- "payer forwarding money it just received" and amounts that match a recent incoming payment
- several mule accounts operated from the same phone ("device shared by several accounts")
- some mules register as small merchants so incoming payments look like sales

## Immediate actions
1. Debit-freeze confirmed mule and cash-out accounts in the ring; place lien on remaining balances.
2. Trace onward transfers from each mule and request holds at the receiving banks.
3. Review KYC of the ring accounts: same address, same introducer, same device or same opening date are strong links.
4. Link every victim payment in the ring to its customer complaint so recoveries can be returned.
5. File the case with law enforcement and the cyber-crime portal with the full ring map (accounts, roles, devices, amounts).

## Prioritisation
Act first on rings with the largest suspicious amount still sitting in mule or cash-out accounts, then on rings with the most victims. A ring with shared devices and many victims is almost never a false positive.

## Common false positives
Group collections (one person collecting trip or gift money from friends and paying a merchant), small shops using personal UPI IDs, and families sharing a phone. These usually lack onward transfers to a cash-out account and have long account histories.
