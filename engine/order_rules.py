"""Rules on an order log with owners (in this repository: synthetic data only): R26 (spoofing), R27 (layering).

Both look for one episode: an account shows large orders on one side of the book, trades a small order on the other
side while they rest, then cancels the large orders almost unfilled within moments of that trade.

* R27 layering: the cancelled orders sit on several price levels. One episode is enough for a signal.
* R26 spoofing: fewer levels, often a single order. One such cancellation can be ordinary, so the rule needs repetition.

Public market data has no owners and no order lifecycle, so neither rule can run on it. An exchange or broker could run
them on its own log. A signal is a reason to review an account, not a finding of intent.
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from trade_rules import digest, ratio, utc

VERSION = 'v1'
SOURCE = 'Synthetic order log (engine/generate_orders.py)'
DATA_KIND = 'synthetic'
TITLES = {'R26': 'Spoofing', 'R27': 'Layering'}
DEFAULTS = dict(
    band_percent='0.5',        # only orders this close to the best price are considered
    max_fill_share='0.05',     # the large orders were cancelled almost unfilled
    max_life_ms=30000,         # and rested only briefly
    cancel_ms=1000,            # cancelled this soon after the trade on the other side
    fill_gap_ms=1000,          # fills closer than this belong to one trade
    pressure_multiple='5',     # cancelled size against the account's own orders on the traded side
    min_depth_share='0.25',    # cancelled size as a share of all visible size on that side, within the band
    layer_levels=3,            # distinct price levels that make it layering
    spoof_repeats=3,           # episodes needed for a spoofing signal
    repeat_window_ms=1800000,  # within this window
)
RANGES = dict(band_percent=('0.01', '10'), max_fill_share=('0', '1'), max_life_ms=(1, 86400000), cancel_ms=(0, 600000),
              fill_gap_ms=(0, 600000), pressure_multiple=('1', '1000'), min_depth_share=('0', '1'), layer_levels=(2, 100),
              spoof_repeats=(1, 1000), repeat_window_ms=(1000, 86400000))
LIMITATIONS = {
    'R26': 'Repeated large orders cancelled right after a small trade on the other side. A hedger or a fast market maker can look similar; intent needs the full history of the account. Slower cancellation or splitting across accounts escapes the rule.',
    'R27': 'Several price levels cancelled right after a small trade on the other side. A strategy that re-prices a whole ladder can look similar; intent needs the full history of the account. Slower cancellation or splitting across accounts escapes the rule.',
}


def parameters(value=None):
    value = {} if value is None else value
    if not isinstance(value, dict) or set(value) - set(DEFAULTS): raise ValueError('Invalid order-rule parameters')
    clean = {}
    for key, raw in dict(DEFAULTS, **value).items():
        low, high = RANGES[key]
        try:
            if type(raw) is bool: raise ValueError()
            number = Decimal(str(raw))
            if not number.is_finite() or not Decimal(low) <= number <= Decimal(high): raise ValueError()
            if isinstance(low, int):
                if number != number.to_integral_value(): raise ValueError()
                clean[key] = int(number)
            else:
                clean[key] = format(number.normalize(), 'f') if number != 0 else '0'
        except (ValueError, InvalidOperation):
            raise ValueError(f'{key}: allowed range {low} to {high}') from None
    return clean


def check_log(log):
    """Return the first problem that makes the log unusable, or None. A broken lifecycle must not give a partial answer."""
    if not log: return 'The order log is empty'
    orders, previous = {}, None
    for e in log:
        if previous and e['seq'] != previous['seq'] + 1: return f"Gap in the order log after seq {previous['seq']}"
        if previous and e['time_ms'] < previous['time_ms']: return f"Time runs backwards at seq {e['seq']}"
        previous = e
        qty = Fraction(e['qty'])
        if qty <= 0 or Fraction(e['price']) <= 0: return f"Invalid price or size at seq {e['seq']}"
        if e['type'] == 'NEW':
            if e['order_id'] in orders: return f"Duplicate order at seq {e['seq']}"
            orders[e['order_id']] = [e['account'], e['side'], qty]
        elif e['type'] in ('FILL', 'CANCEL'):
            known = orders.get(e['order_id'])
            if not known: return f"Unknown order at seq {e['seq']}"
            if known[:2] != [e['account'], e['side']]: return f"Order owner or side changed at seq {e['seq']}"
            if qty > known[2]: return f"More than the open size at seq {e['seq']}"
            known[2] -= qty
        else:
            return f"Unknown event type at seq {e['seq']}"
    return None


def replay(log, params):
    """Rebuild the book event by event. Take a snapshot each time an account starts a trade on one side."""
    band = Fraction(params['band_percent']) / 100
    orders, book, latest, snapshots = {}, {}, {}, []
    for e in log:
        if e['type'] == 'NEW':
            order = dict(id=e['order_id'], account=e['account'], side=e['side'], price=Fraction(e['price']), qty=Fraction(e['qty']),
                         left=Fraction(e['qty']), filled=Fraction(0), placed=e['time_ms'], cancelled=None, events=[e])
            orders[order['id']] = order
            if e['tif'] == 'GTC': book[order['id']] = order
            continue
        order = orders[e['order_id']]; order['events'].append(e)
        if e['type'] == 'FILL':
            key = (e['account'], e['side']); current = latest.get(key)
            if current and e['time_ms'] - current['last'] <= params['fill_gap_ms']:
                current['last'] = e['time_ms']; current['fills'].append(e)
            else:
                current = latest[key] = dict(account=e['account'], side=e['side'], first=e['time_ms'], last=e['time_ms'], fills=[e])
                resting = [o for o in book.values() if o['side'] != e['side']]
                if resting:
                    best = (min if e['side'] == 'BUY' else max)(o['price'] for o in resting)
                    near = [o for o in resting if abs(o['price'] - best) <= best * band]
                    # The account's own open size on the traded side, including the order now trading.
                    own = [o for o in {**book, order['id']: order}.values() if o['account'] == e['account'] and o['side'] == e['side']]
                    current.update(depth=sum(o['left'] for o in near), opposite=[o for o in near if o['account'] == e['account']],
                                   own=sum(o['left'] for o in own))
                    snapshots.append(current)
            order['filled'] += Fraction(e['qty'])
        else:
            order['cancelled'] = e['time_ms']
        order['left'] -= Fraction(e['qty'])
        if not order['left']: book.pop(order['id'], None)
    return snapshots


def find_episodes(log, params):
    episodes = []
    for s in replay(log, params):
        pulled = [o for o in s['opposite'] if o['cancelled'] is not None and 0 <= o['cancelled'] - s['last'] <= params['cancel_ms']
                  and o['cancelled'] - o['placed'] <= params['max_life_ms']
                  and o['filled'] <= o['qty'] * Fraction(params['max_fill_share'])]
        if not pulled: continue
        size = sum(o['qty'] - o['filled'] for o in pulled); pressure = size / s['own']; depth_share = size / s['depth']
        if pressure < Fraction(params['pressure_multiple']) or depth_share < Fraction(params['min_depth_share']): continue
        episodes.append(dict(account=s['account'], time_ms=s['first'], cancelled_side='SELL' if s['side'] == 'BUY' else 'BUY',
                             traded_side=s['side'], traded=sum(Fraction(f['qty']) for f in s['fills']), cancelled=size,
                             levels=len({o['price'] for o in pulled}), pressure=pressure, depth_share=depth_share,
                             delay=max(o['cancelled'] for o in pulled) - s['last'],
                             events=sorted([e for o in pulled for e in o['events']] + s['fills'], key=lambda e: e['seq'])))
    return episodes


def describe(e):
    return dict(time=utc(e['time_ms']), cancelled_side=e['cancelled_side'], cancelled_quantity=ratio(e['cancelled'], 3),
                price_levels=e['levels'], traded_side=e['traded_side'], traded_quantity=ratio(e['traded'], 3),
                pressure_multiple=ratio(e['pressure'], 2), depth_share=ratio(e['depth_share'], 4), cancel_delay_ms=e['delay'])


def make_alert(report, rule, episodes, reason):
    last = episodes[-1]; name = rule + '-' + VERSION
    return dict(id=digest([name, report['symbol'], last['account'], last['time_ms'], report['dataset_version'], report['parameters']]),
                rule=name, title=TITLES[rule], data_kind=DATA_KIND, account=last['account'], reason=reason,
                event_time=utc(last['time_ms']), symbol=report['symbol'], parameters=report['parameters'],
                episodes=[describe(e) for e in episodes], raw_events=[event for e in episodes for event in e['events']],
                dataset_version=report['dataset_version'], source=SOURCE, limitation=LIMITATIONS[rule])


def analyze_orders(symbol, log, value=None):
    params = parameters(value)
    report = dict(symbol=symbol, kind='orders', parameters=params, data_kind=DATA_KIND, coverage='Complete', errors=[], signals=[],
                  calculated_at=datetime.now(timezone.utc).isoformat(), received_events=len(log), dataset_version=digest(log), episodes=0)
    problem = check_log(log)
    if problem:
        report.update(coverage='Blocked', errors=[problem]); return report
    episodes = find_episodes(log, params); report['episodes'] = len(episodes)
    recent = {}
    for e in episodes:
        detail = (f"{e['cancelled_side']} orders for {ratio(e['cancelled'], 1)} on {e['levels']} level(s) cancelled {e['delay']} ms after a "
                  f"{e['traded_side']} of {ratio(e['traded'], 1)} · {ratio(e['depth_share'] * 100, 0)}% of visible depth")
        if e['levels'] >= params['layer_levels']:
            report['signals'].append(make_alert(report, 'R27', [e], e['account'] + ': ' + detail))
            continue
        series = [x for x in recent.get(e['account'], []) if e['time_ms'] - x['time_ms'] <= params['repeat_window_ms']] + [e]
        if len(series) >= params['spoof_repeats']:
            report['signals'].append(make_alert(report, 'R26', series, f"{e['account']}: {len(series)} episodes, last: {detail}"))
            series = []   # the next signal needs a new series
        recent[e['account']] = series
    return report
