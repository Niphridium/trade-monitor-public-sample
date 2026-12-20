"""Deterministic synthetic aggregate trades for the SYN/USDT demo market.

Every price, size and identifier here is invented. The generator builds two UTC days:

* day 1 (2026-11-02): ordinary trading with four planted patterns and one decoy
  - 09:15 mirror prints (R15 / TRD-02)
  - 11:40 momentum ignition with reversion (R18 / TRD-03)
  - 14:05 painting the tape (R19 / TRD-04)
  - 16:30 decoy: a news-like jump that does not revert (should NOT fire R18)
* day 2 (2026-11-03): sizes drawn without a Benford-like spread, as in wash-trading studies (R14 / TRD-01)

Trades use the public aggTrades layout: [aggId, price, qty, firstTradeId, lastTradeId, timeMs, buyerIsMaker].
"""
import json
import random
import sys
from datetime import datetime, timezone

MINUTE = 60000
DAY1 = int(datetime(2026, 11, 2, tzinfo=timezone.utc).timestamp() * 1000)
DAY2 = DAY1 + 1440 * MINUTE
SYMBOL = 'SYNUSDT'
PLANTED = {'R15': '09:15', 'R18': '11:40', 'R19': '14:05'}
DECOY = '16:30'


def at(day, hhmm):
    h, m = map(int, hhmm.split(':'))
    return day + (h * 60 + m) * MINUTE


class Tape:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.agg = 1
        self.fill = 1
        self.price = 100.0

    def trade(self, t_ms, price, qty, buyer_is_maker, fills=1):
        row = [self.agg, f'{price:.4f}', qty, self.fill, self.fill + fills - 1, t_ms, buyer_is_maker]
        self.agg += 1
        self.fill += fills
        return row

    def natural_qty(self):
        # Log-uniform sizes give first digits close to Benford; a few people still type round sizes.
        if self.rng.random() < 0.04:
            return self.rng.choice(['1', '2', '5', '10', '0.5'])
        return f'{10 ** self.rng.uniform(-2, 1.7):.4f}'.rstrip('0').rstrip('.')

    def ordinary_minute(self, start, n=None, qty=None):
        n = n or self.rng.randint(28, 52)
        times = sorted(self.rng.randint(0, MINUTE - 1) for _ in range(n))
        out = []
        for dt in times:
            self.price *= 1 + self.rng.gauss(0, 0.00012)
            out.append(self.trade(start + dt, self.price, (qty or self.natural_qty)(), self.rng.random() < 0.5,
                                  self.rng.randint(1, 3)))
        return out


def minute_record(start, trades):
    trades.sort(key=lambda t: (t[5], t[0]))
    return dict(open_ms=start, first_id=trades[0][0] if trades else None, last_id=trades[-1][0] if trades else None,
                trades=trades)


def renumber(minutes):
    """Keep aggregate IDs increasing in time order after planted trades are mixed in."""
    agg = 1
    for m in minutes:
        for t in m['trades']:
            t[0] = agg
            agg += 1
        m['first_id'] = m['trades'][0][0] if m['trades'] else None
        m['last_id'] = m['trades'][-1][0] if m['trades'] else None
    return minutes


def build_day1(seed=7):
    tape = Tape(seed)
    minutes = []
    reversion_left = 0
    for i in range(1440):
        start = DAY1 + i * MINUTE
        quiet = start == at(DAY1, PLANTED['R19'])
        trades = tape.ordinary_minute(start, n=6 if quiet else None)
        if start == at(DAY1, PLANTED['R15']):
            # 30 mirror pairs: same price and size, opposite aggressor, 120 ms apart.
            p = tape.price
            for k in range(30):
                t0 = start + 1500 + k * 1700
                trades.append(tape.trade(t0, p, '20', False))
                trades.append(tape.trade(t0 + 120, p, '20', True))
        if start == at(DAY1, PLANTED['R18']):
            # Buy sweeps push the price 0.9% to a peak, then the next minutes give most of it back.
            base = tape.price
            for k in range(60):
                p = base * (1 + 0.009 * (k + 1) / 60)
                trades.append(tape.trade(start + 20000 + k * 300, p, '35', False, fills=8))
            tape.price = base * 1.009
            reversion_left = 5
        elif reversion_left:
            tape.price *= 1 - 0.0016
            reversion_left -= 1
        if start == at(DAY1, PLANTED['R19']):
            p = tape.price
            for k in range(520):
                trades.append(tape.trade(start + 2000 + k * 100, p * (1 + tape.rng.choice([-1, 0, 1]) * 0.00001),
                                         '0.05', tape.rng.random() < 0.5))
        if start == at(DAY1, DECOY):
            # A jump with heavy volume and sweeps, but the price stays up: news, not ignition.
            base = tape.price
            for k in range(60):
                p = base * (1 + 0.012 * (k + 1) / 60)
                trades.append(tape.trade(start + 20000 + k * 300, p, '35', False, fills=8))
            tape.price = base * 1.012
        minutes.append(minute_record(start, trades))
    return renumber(minutes)


def build_day2(seed=11):
    tape = Tape(seed)
    uniform = lambda: f'{tape.rng.uniform(0.5, 1.5):.3f}'
    minutes = [minute_record(DAY2 + i * MINUTE, tape.ordinary_minute(DAY2 + i * MINUTE, qty=uniform)) for i in range(1440)]
    return renumber(minutes)


def main(path='data/synthetic-trades.json'):
    data = dict(contract='synthetic-aggtrades/1', data_kind='synthetic', symbol=SYMBOL,
                note='Invented market. No real exchange, account or customer data.',
                planted=dict(PLANTED, R14='2026-11-03'), decoy=DECOY,
                day1=build_day1(), day2=build_day2())
    with open(path, 'w') as f:
        json.dump(data, f, separators=(',', ':'))
    print(path, sum(len(m['trades']) for m in data['day1'] + data['day2']), 'trades')


if __name__ == '__main__':
    main(*sys.argv[1:])
