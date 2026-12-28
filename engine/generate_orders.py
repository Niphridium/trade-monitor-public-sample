"""Deterministic synthetic order log for the SYN/USDT demo market: every order, fill and cancellation, with an owner.

Every price, size, order and account here is invented. A small price-time matching engine builds three hours
(2026-11-02, 10:00-13:00 UTC) of ordinary trading and mixes in two planted patterns and three decoys:

* ACC-SPOOF    10:40, 10:46, 10:52  one large bid, a small sale into a buyer, the bid is pulled (R26 / LOG-03)
* ACC-LAYER    11:25                the same idea with five bids at five price levels (R27 / LOG-04)
* ACC-MAKER    all session          decoy: market maker, quotes both sides evenly and re-quotes after every fill
* ACC-CHANGE   12:05, 12:08, 12:11  decoy: large bids cancelled with no trade on the other side
* ACC-LADDER   12:30                decoy: five bids and a small sale, but the bids stay in the book

Each event is a dict: seq, time_ms, type (NEW, FILL, CANCEL), order_id, account, side, price, qty.
NEW also carries tif: GTC rests in the book, IOC trades at once and never rests.
"""
import heapq
import json
import random
import sys
from datetime import datetime, timezone

MINUTE = 60000
START = int(datetime(2026, 11, 2, 10, tzinfo=timezone.utc).timestamp() * 1000)
LENGTH = 180 * MINUTE
SYMBOL = 'SYNUSDT'
SPOOF, LAYER, MAKER, CHANGE, LADDER = 'ACC-SPOOF', 'ACC-LAYER', 'ACC-MAKER', 'ACC-CHANGE', 'ACC-LADDER'


def at(hhmm):
    h, m = map(int, hhmm.split(':'))
    return START + ((h - 10) * 60 + m) * MINUTE


class Exchange:
    """Price-time priority matching. Prices are integer ticks of 0.01, sizes integer thousandths."""

    def __init__(self):
        self.log = []
        self.book = {}
        self.next_id = 1

    def emit(self, t, kind, order, qty, **extra):
        self.log.append(dict(seq=len(self.log) + 1, time_ms=t, type=kind, order_id=order['id'], account=order['account'],
                             side=order['side'], price=f"{order['price'] / 100:.2f}", qty=f'{qty / 1000:.3f}', **extra))

    def best(self, side):
        prices = [o['price'] for o in self.book.values() if o['side'] == side]
        return max(prices) if side == 'BUY' else min(prices)

    def crossing(self, side, price):
        found = [o for o in self.book.values() if o['side'] != side and
                 (o['price'] <= price if side == 'BUY' else o['price'] >= price)]
        return sorted(found, key=lambda o: (o['price'] if side == 'BUY' else -o['price'], o['id']))

    def submit(self, t, account, side, price, qty):
        makers = self.crossing(side, price)
        order = dict(id=self.next_id, account=account, side=side, price=price, left=qty)
        self.next_id += 1
        self.emit(t, 'NEW', order, qty, tif='IOC' if makers else 'GTC')
        if not makers:
            self.book[order['id']] = order
            return order['id']
        for maker in makers:
            size = min(order['left'], maker['left'])
            self.emit(t, 'FILL', maker, size)
            self.emit(t, 'FILL', dict(order, price=maker['price']), size)
            maker['left'] -= size
            order['left'] -= size
            if not maker['left']:
                del self.book[maker['id']]
            if not order['left']:
                break
        if order['left']:
            self.emit(t, 'CANCEL', order, order['left'])
        return None

    def cancel(self, t, order_id):
        order = self.book.pop(order_id, None)
        if order:
            self.emit(t, 'CANCEL', order, order['left'])


class Session:
    def __init__(self, seed, slow_cancel_ms=0):
        self.rng = random.Random(seed)
        self.exchange = Exchange()
        self.fair = 10000.0
        self.slow = slow_cancel_ms
        self.quotes = []
        self.baits = {}     # small sale order -> what its owner does once it has traded in full
        self.queue = []
        self.counter = 0

    def plan(self, t, action):
        self.counter += 1
        heapq.heappush(self.queue, (t, self.counter, action))

    def ordinary(self, t):
        """One order from one of 60 ordinary accounts. About one in six crosses the spread and trades."""
        self.fair += self.rng.gauss(0, 0.35)
        side = self.rng.choice(['BUY', 'SELL'])
        sign = 1 if side == 'BUY' else -1
        offset = 4 if self.rng.random() < 0.18 else -self.rng.randint(1, 25)
        order_id = self.exchange.submit(t, f'ACC-{self.rng.randint(1, 60):03d}', side, round(self.fair) + sign * offset,
                                        round(1000 * 10 ** self.rng.uniform(-1, 0.9)))
        if order_id:
            self.plan(t + self.rng.randint(4000, 150000), lambda now: self.exchange.cancel(now, order_id))

    def requote(self, t):
        for order_id in self.quotes:
            self.exchange.cancel(t, order_id)
        self.quotes = []
        for k in (3, 6, 9):
            for side, sign in (('BUY', -1), ('SELL', 1)):
                order_id = self.exchange.submit(t, MAKER, side, round(self.fair) + sign * k, 4000)
                if order_id:
                    self.quotes.append(order_id)

    def bait(self, t, account, levels, size, sale, pull_after):
        """Rest a small sale, show size on the bid, let a buyer take the sale, then pull the bids."""
        state = {}

        def place_sale(now):
            state['ask'] = max(self.exchange.best('SELL') - 1, self.exchange.best('BUY') + 1)
            order_id = self.exchange.submit(now, account, 'SELL', state['ask'], sale)
            self.baits[order_id] = lambda done: self.plan(done + pull_after, pull_bids)

        def place_bids(now):
            top = self.exchange.best('BUY')
            state['bids'] = [self.exchange.submit(now, account, 'BUY', top - 1 - k, size) for k in range(levels)]

        def buyer(now):
            ahead = self.exchange.crossing('BUY', state['ask'])
            if ahead:
                self.exchange.submit(now, 'ACC-BUYER', 'BUY', state['ask'], sum(o['left'] for o in ahead))

        def pull_bids(now):
            for order_id in state.get('bids', []):
                self.exchange.cancel(now, order_id)

        for delay, action in ((0, place_sale), (400, place_bids), (2600, buyer)):
            self.plan(t + delay, action)

    def change_of_mind(self, t):
        def place(now):
            order_id = self.exchange.submit(now, CHANGE, 'BUY', self.exchange.best('BUY') - 1, 60000)
            self.plan(now + 3000, lambda later: self.exchange.cancel(later, order_id))
        self.plan(t, place)

    def run(self):
        t = START
        while t < START + LENGTH:
            self.plan(t, self.ordinary)
            t += self.rng.randint(150, 1100)
        for k in range(2000, LENGTH, 5000):
            self.plan(START + k, self.requote)
        for hhmm in ('10:40', '10:46', '10:52'):
            self.bait(at(hhmm) + 15000, SPOOF, 1, 60000, 2000, 350 + self.slow)
        self.bait(at('11:25') + 20000, LAYER, 5, 15000, 3000, 350 + self.slow)
        for hhmm in ('12:05', '12:08', '12:11'):
            self.change_of_mind(at(hhmm) + 10000)
        self.bait(at('12:30') + 10000, LADDER, 5, 15000, 3000, 9 * MINUTE)
        while self.queue and self.queue[0][0] < START + LENGTH:
            t, _, action = heapq.heappop(self.queue)
            seen = len(self.exchange.log)
            action(t)
            # A market maker replaces its quotes as soon as one of them trades.
            if any(e['type'] == 'FILL' and e['account'] == MAKER for e in self.exchange.log[seen:]):
                self.plan(t + 200, self.requote)
            for order_id in [i for i in self.baits if i not in self.exchange.book]:
                self.baits.pop(order_id)(t)
        return self.exchange.log


def build_log(seed=26, slow_cancel_ms=0):
    """slow_cancel_ms delays the planted cancellations; the tests use it to show where the rules stop seeing them."""
    return Session(seed, slow_cancel_ms).run()


def main(path='data/synthetic-orders.json'):
    log = build_log()
    with open(path, 'w') as f:
        json.dump(dict(contract='synthetic-orderlog/1', data_kind='synthetic', symbol=SYMBOL,
                       note='Invented market. No real exchange, account or customer data.', events=log), f, separators=(',', ':'))
    print(path, len(log), 'events')


if __name__ == '__main__':
    main(*sys.argv[1:])
