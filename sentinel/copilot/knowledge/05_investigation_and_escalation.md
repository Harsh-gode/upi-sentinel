# Procedure: Investigating and Escalating an Alert

> Illustrative internal procedure written for the UPI Sentinel project. Not an official bank or regulator document.

## Decision meanings
- **ALLOW** - payment goes through; no action.
- **REVIEW** - payment is held for an analyst. Target: decide within 15 minutes, because a long hold hurts genuine customers.
- **BLOCK** - payment is stopped automatically. The BLOCK threshold is tuned for at least 97% precision on validation data, so most blocks are real fraud, but every block must still be confirmed with the customer.

## Standard steps for any alert
1. Read the top reasons (SHAP contributions). They say *which signals* drove the score, not proof of fraud.
2. Open the payer's account profile: history length, usual amounts, devices, cities.
3. Open the payee: is it part of a detected ring? What role? How many different people paid it today?
4. Check the payment note for scam wording.
5. Decide: release, keep blocked, or escalate. Record the reason in one or two sentences.

## Escalation matrix
- Single REVIEW with a clear innocent explanation (new phone, travel, known payee): release and note it.
- Any payment to an account in a detected ring: escalate to the mule-network queue.
- Confirmed account takeover: freeze the account and follow the ATO playbook.
- Customer reports being tricked into approving a collect request: follow the collect-scam playbook and help them report to 1930 / cybercrime.gov.in.
- Total suspicious amount above Rs 5,00,000 in one ring, or more than 20 victims: notify the fraud-operations lead the same day.

## Writing a case report
A good case report states: what happened (facts with amounts, times and account IDs), why it was flagged (top signals), what the network shows (ring, role, victims), what action was taken, and what still needs to be done. Never state a conclusion the evidence does not support; say "suspected" until confirmed.

## Data protection
Share account details only with authorised investigators. Mask customer phone numbers and names in reports sent outside the fraud team.
