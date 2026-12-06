# Playbook: Collect-Request Scams

> Illustrative internal playbook written for the UPI Sentinel project. Not an official bank or regulator document.

## What it looks like
A UPI collect request lets someone *request* money; the victim approves it by entering their UPI PIN. Scammers send collect requests with a convincing reason and pressure the victim to approve quickly. Many victims believe entering the PIN will *receive* money.

Common pretexts seen in payment notes:
- "KYC update charges", "bank KYC pending fine", "account unblock verification"
- "refund processing fee", "amazon refund verify", "cashback verification"
- "lottery prize tax", "KBC prize GST", "gift card claim fee"
- "job registration fee", "part time job task deposit", "work from home security deposit"
- "electricity disconnection fine", "SIM block reactivation charge"
- marketplace frauds: "OLX advance for item", "army officer advance payment"
- urgency words: "urgent", "immediately", "today only", "2nd attempt"

## Why it is hard to detect
The victim pays from their own phone, in their own city, at a normal hour, so device and location checks look clean. The strongest signals are:
- the payment note (UPI Sentinel's NLP model scores how scam-like it is)
- a collect request from a payee the victim has never paid
- a payee that receives money from many unrelated people and forwards it quickly
- a repeated request for the same amount minutes later ("retry")

## Immediate actions
1. Hold the payment if it has not settled. If it has, raise a recall request at once - speed matters.
2. Call the customer and explain clearly: *approving a collect request always sends money; it never receives it.*
3. Block the requesting account from sending further collect requests to the customer.
4. Escalate the payee account for mule investigation.
5. Advise the customer to report the fraud on the national cyber-crime helpline 1930 or at cybercrime.gov.in, and keep the complaint number on the case.

## Customer education points
Banks and government departments never ask for fees through UPI collect requests. Do not approve requests from unknown people. Do not install apps or share screens at a caller's request.
