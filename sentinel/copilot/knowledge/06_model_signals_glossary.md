# Glossary: UPI Sentinel Model Signals

> Reference for analysts reading alert explanations.

## Behaviour of the payer
- **amount unusual for this payer** - how many standard deviations the amount is from the payer's own average (log scale).
- **payments sent in last 10 minutes / last hour / last 24 hours** - velocity. Bursts are typical of account takeover.
- **time since payer's previous transaction** - very short gaps plus high amounts suggest automated draining.
- **night-time transaction** - between midnight and 5 am. Weak on its own.

## Device and location
- **new device for this payer** - device never used by this account before.
- **device shared by several accounts** - how many accounts have paid from this phone. Attackers and mule herders reuse phones; families also share phones, so combine with other signals.
- **new location for this payer** - city never seen for this account.

## The payee
- **payee account age** - young accounts are more often mules.
- **payee receiving from many people** - number of different payers in the last 24 hours.
- **payee quickly forwards what it receives** - outgoing / incoming amount in the last 24 hours. Near 100% is a mule signature.

## Pass-through
- **payer received money recently** and **payer forwarding money it just received** - the payer is moving money it just got.
- **amount matches money just received** - the amount is within a few percent of a recent incoming payment.

## Payment note (NLP)
- **scam-like payment note** - probability from the NLP model (TF-IDF words and character n-grams plus logistic regression) that the note reads like a scam pretext.

## Network (graph engine)
- **ring** - group of accounts linked by suspicious money flows or shared phones.
- **role** - victim, mule or cash-out, from the direction of suspicious money.
- **pattern** - `mule_network` (victims pay in) or `money_cycling` (loops with no outside victims).
