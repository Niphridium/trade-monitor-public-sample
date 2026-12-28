# Case walkthrough: ACC-LAYER, 11:25 UTC

A worked review of one signal from the synthetic order log. The market, the account and every order are invented.

**Signal.** R27-v1 (LOG-04, layering), SYN/USDT, 2026-11-02 11:25 UTC. Reproduce it with `python3 run_orders_demo.py report.json` in `engine/`.

## What happened

| Time (UTC) | Event | Side | Price | Size |
|---|---|---|---|---|
| 11:25:20.000 | Order placed | SELL | 99.51 | 3 |
| 11:25:20.400 | Five orders placed | BUY | 99.46, 99.45, 99.44, 99.43, 99.42 | 15 each, 75 in total |
| 11:25:21.251 | Fill | SELL | 99.51 | 1.230 |
| 11:25:22.149 | Fill | SELL | 99.51 | 0.798 |
| 11:25:22.600 | Fill, the sale is complete | SELL | 99.51 | 0.972 |
| 11:25:22.950 | All five orders cancelled, nothing filled | BUY | same five prices | 75 |

## Why the rule fired

| Check | Value | Threshold |
|---|---|---|
| Price levels cancelled | 5 | at least 3 |
| Cancelled size against the account's own sale | 25x | at least 5x |
| Share of visible bids within 0.5% of the best bid | 42% | at least 25% |
| Time from the last fill to the cancellation | 350 ms | at most 1,000 ms |
| Filled part of the cancelled orders | 0% | at most 5% |

For about two and a half seconds this account was 42% of the visible demand near the best price. It bought nothing. It sold 3 units, and the demand disappeared 350 ms later.

## What an analyst would check next

1. **Repetition.** Does the account do this on other days or in other pairs? One episode supports a review, not a conclusion.
2. **An ordinary explanation.** Is this a quoting strategy that re-prices the whole ladder? A market maker would normally put new orders back; this account did not return.
3. **Effect.** Did other participants buy because of the bids? The log shows that buyers traded, not why.
4. **Linked accounts.** Who bought, and is any buyer related to the seller?
5. **The client.** Stated strategy, API use, earlier alerts, any explanation already given.

## Decision

In this example: **escalate for a wider review of the account.** The pattern is clear, but intent is not established by one episode. Whether it becomes a suspicious transaction and order report depends on the checks above and on the rules that apply to the venue.
