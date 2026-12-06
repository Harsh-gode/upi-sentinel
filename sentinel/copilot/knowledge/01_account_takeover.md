# Playbook: Account Takeover (ATO)

> Illustrative internal playbook written for the UPI Sentinel project. Not an official bank or regulator document.

## What it looks like
An attacker gains control of a customer's UPI app, usually through a SIM swap, a remote-access app the victim was tricked into installing, or a leaked UPI PIN together with OTP interception. The attacker then drains the account as fast as possible before the customer notices.

Typical signals in UPI Sentinel:
- a device never seen before on this account, often one already used by several other accounts
- a burst of high-value transfers within minutes ("payments sent in last 10 minutes / last hour")
- payees the customer has never paid before, frequently young accounts that receive money from many unrelated people
- amounts far above the customer's usual spending (high amount z-score)
- sometimes a change of city, or activity at night

## Immediate actions
1. If the decision is BLOCK, keep the payment blocked. If REVIEW, place a temporary debit freeze on the account while investigating.
2. Contact the customer on their registered mobile number through a verified channel - never on a number supplied in the payment flow.
3. Ask whether they recently installed a screen-sharing or "support" app, received a SIM-change message, or shared an OTP.
4. If the customer confirms they did not make the payments, de-register the new device, reset UPI credentials and keep the freeze until re-verification.
5. Request a hold on the receiving accounts (see the money mule playbook) and raise recall requests for already-settled transfers.

## Evidence to record
Device ID and first-seen time, IP/location where available, the full list of payments in the burst, payee accounts and their ring membership, and the customer's confirmation call notes.

## Common false positives
A customer who has just bought a new phone and pays a known payee, or a customer travelling. These usually show a new device or city but no burst of transfers to new payees and no link to suspicious receiving accounts.
