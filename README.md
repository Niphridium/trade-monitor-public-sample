# Trade Monitor · Public Synthetic Sample

![Trade Monitor public synthetic sample](assets/cover.png)

A small, interactive example of a market-surveillance review: select an event, inspect its minute on a price-and-volume chart, and check the calculation against the generated source values.

**Every price and volume is synthetic.** `DEMO/USDT` is a fictitious market. This repository contains an independent demonstration, not the full local application or its database.

[Open the interactive sample](https://niphridium.github.io/trade-monitor-public-sample/)

## Try it

Open `index.html` in a browser. No installation, account, API key or exchange connection is required. English and Russian are available. JSON evidence download was checked in Chrome on macOS; other browser versions have not been exhaustively tested.

The default fixture contains 96 one-minute candles, three review events and five individual signals:

- R04: quote volume at least 5 times the median of the previous 20 minutes. The current minute is excluded from the median.
- R05: at least 80% of quote volume attributed to either the buying or selling initiating side.

The sample groups simultaneous signals by minute. Both calculations remain visible in the evidence panel. You can change the thresholds and download the selected synthetic evidence as JSON, including its previous 20 minutes.

These are two illustrative rules. A signal does not identify a trader, establish intent or prove market abuse. Tests verify this fixture's calculations and behavior; they do not establish detection accuracy. No regulatory approval or vendor affiliation is claimed.

## Check the calculations

With Node.js installed:

```sh
node --test tests/*.cjs
```

`model.js` generates the fixed fixture from a deterministic seed. The tests cover reproducibility, warm-up, current-minute exclusion, threshold boundaries, grouping and evidence export. Synthetic values use JavaScript numbers and are intended for demonstration, not financial accounting.

## Trade-level rules (Python)

`engine/` holds four trade-level rules taken from the full application, run here on an invented market, `SYN/USDT`. Trades follow the public aggregate-trades layout, but every price, size and ID comes from `engine/generate.py` with a fixed seed.

| Code | Rule | What it looks for |
|---|---|---|
| TRD-02 (R15) | Mirror prints | Adjacent trades with the same price and size, opposite aggressor, within 500 ms; at least 5 pairs and 20% of the minute's volume |
| TRD-03 (R18) | Momentum ignition | One-sided level sweeps, a move of at least 0.3% to the minute's peak, volume at least 3x the 20-minute median, and at least half of the move given back within 5 minutes |
| TRD-04 (R19) | Painting the tape | Trade count at least 5x the median, at least 60% of trades under 10 USDT, price change within 0.05% |
| TRD-01 (R14) | Daily trade-size statistics | First digits of sizes against Benford (MAD at least 0.015) without a preference for round sizes, after Cong et al. (2023) |

The synthetic tape plants one case of each pattern and one decoy: a news-like jump with sweeps and heavy volume that does not revert. The decoy should not fire momentum ignition.

```sh
cd engine
python3 run_demo.py          # one line per signal
python3 -m unittest discover -s tests -v
```

Expected output:

```
R15-v1 2026-11-02T09:15 | Mirror pairs: 27 · 74.6% of minute volume
R18-v1 2026-11-02T11:40 | Aggressor BUY · level sweeps: 60 · move 0.947% · volume 10.00x median · reversion 65% in 5 min
R19-v1 2026-11-02T14:05 | Trades: 526 · 13.66x median · tiny 99% · price change 0.0084%
R14-v1 2026-11-03T23:59 | Day 2026-11-03: first-digit MAD 0.0884 (threshold 0.015), round-size clustering 0.893 (≤ 1)
```

Each signal carries its parameters, statistics, the trades behind it and a SHA-256 dataset version, so the same input and thresholds give the same result. A gap in the minutes blocks the calculation instead of producing a partial answer.

Public trade data has no account identity. These rules point at a minute or a day on a pair for review; they do not identify a trader or prove intent. Planted cases show that the rules fire where they should on this fixture, not how they perform on real markets. Python 3.10+, standard library only.

## Order-level rules: spoofing and layering (Python)

Trades alone cannot show spoofing: the evidence is in orders that were cancelled. `engine/generate_orders.py` builds a three-hour synthetic order log for `SYN/USDT` with a small matching engine: every order, fill and cancellation, each with an invented account. `engine/order_rules.py` rebuilds the book from that log and runs two rules.

| Code | Rule | What it looks for |
|---|---|---|
| LOG-03 (R26) | Spoofing | Large orders cancelled within 1 second after the account's small trade on the other side; at least 3 episodes in 30 minutes |
| LOG-04 (R27) | Layering | The same, with the cancelled orders on at least 3 price levels; one episode is enough |

In both, the cancelled size must be at least 5x the account's own order on the traded side and at least 25% of the visible size near the best price, almost unfilled, and resting for no more than 30 seconds.

The log also holds three decoys that must stay silent: a market maker who quotes both sides and re-quotes after every fill, an account that cancels large bids without trading, and a buyer whose ladder stays in the book.

```sh
cd engine
python3 run_orders_demo.py
```

```
R26-v1 2026-11-02T10:52 | ACC-SPOOF: 3 episodes, last: BUY orders for 60.0 on 1 level(s) cancelled 350 ms after a SELL of 2.0 · 39% of visible depth
R27-v1 2026-11-02T11:25 | ACC-LAYER: BUY orders for 75.0 on 5 level(s) cancelled 350 ms after a SELL of 3.0 · 42% of visible depth
```

[Case walkthrough: how an analyst would read the layering signal](docs/CASE_LAYERING.md)

Known limits: cancelling more slowly or splitting the behaviour across accounts escapes these rules, and a test keeps the first one visible. The thresholds are illustrative and have not been calibrated on real orders. Public market data has no owners, so these rules need an exchange's or broker's own log.

## Privacy

No employer, customer, account or actual exchange data is included. The page has no application backend, telemetry, external scripts, fonts or automatic market requests. It generates data in the browser. Opening the public website still sends normal web requests to its hosting provider. See [PRIVACY.md](PRIVACY.md).

Independent personal project. MIT licensed.

![Synthetic sample interface](assets/preview.jpg)
