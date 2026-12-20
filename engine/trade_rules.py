"""Rules on aggregate trades (in this repository: synthetic data only): R14 (daily trade-size statistics), R15 (mirror prints),
R18 (momentum ignition), R19 (painting the tape).

Trades are [aggId, price, qty, firstTradeId, lastTradeId, timeMs, buyerIsMaker]; buyerIsMaker=True means the
aggressor (taker) sold. Public data carries no account identity: every match is an indicator for review.
"""
import hashlib
import json
import math
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from statistics import median

MINUTE = 60000
BASELINE = 20
AFTER = 5
VERSION = 'v1'
VENUE = 'SYN'
SOURCE = 'Synthetic aggregate trades (engine/generate.py)'
DATA_KIND = 'synthetic'
TITLES = {'R14': 'Daily trade-size statistics', 'R15': 'Mirror prints',
          'R18': 'Momentum ignition', 'R19': 'Painting the tape'}
DEFAULTS = {
    'R14': dict(min_trades=10000, mad_threshold='0.015', clustering_max='1'),
    'R15': dict(pair_ms=500, min_pairs=5, pair_share='0.2', min_quote='50000'),
    'R18': dict(sweep_fills=5, min_sweeps=3, side_share='0.7', move_percent='0.3', volume_multiple='3',
                reversion_share='0.5', min_quote='100000'),
    'R19': dict(count_multiple='5', min_trades=200, tiny_quote='10', tiny_share='0.6', max_change_percent='0.05'),
}
LIMITATIONS = {
    'R14': 'First digits of trade sizes against Benford (MAD, Nigrini) plus clustering at round sizes (Cong et al., 2023). Algorithmic trading also deviates, so this is a daily indicator for the pair, not proof and not a pointer to a participant.',
    'R15': 'Adjacent aggregate trades with the same price and size, opposite aggressor side and a time gap within the limit. Participants are unknown: self-trades and two market makers quoting the same lot look the same.',
    'R18': 'One-sided aggressive trades sweeping several levels (large l-f+1), a volume spike, a move to the minute peak and a reversion within 5 minutes. News and liquidations look similar.',
    'R19': 'A burst of very small trades while the price barely moves. Order-slicing bots look the same; intent is not determined.',
}
INTEGER_KEYS = {'min_trades', 'pair_ms', 'min_pairs', 'sweep_fills', 'min_sweeps'}
RANGES = {'min_trades': (1, 100000000), 'pair_ms': (0, 60000), 'min_pairs': (1, 100000), 'sweep_fills': (2, 100000),
          'min_sweeps': (1, 100000), 'mad_threshold': ('0.0001', '1'), 'clustering_max': ('0', '1000'),
          'pair_share': ('0', '1'), 'min_quote': ('0', '1000000000000'), 'side_share': ('0.5', '1'),
          'move_percent': ('0.001', '100'), 'volume_multiple': ('1.01', '1000'), 'reversion_share': ('0', '10'),
          'count_multiple': ('1.01', '1000'), 'tiny_quote': ('0', '1000000000'), 'tiny_share': ('0', '1'),
          'max_change_percent': ('0', '100')}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def parameters(value=None):
    value = {} if value is None else value
    if not isinstance(value, dict) or set(value) - set(DEFAULTS): raise ValueError('Invalid trade-rule parameters')
    result = {}
    for rule, defaults in DEFAULTS.items():
        given = value.get(rule, {})
        if not isinstance(given, dict) or set(given) - set(defaults): raise ValueError('Invalid parameters for ' + rule)
        merged = dict(defaults, **given); clean = {}
        for key, raw in merged.items():
            low, high = RANGES[key]
            try:
                if key in INTEGER_KEYS:
                    if type(raw) is bool: raise ValueError()
                    number = Decimal(str(raw))
                    if number != number.to_integral_value(): raise ValueError()
                    number = int(number)
                    if not low <= number <= high: raise ValueError()
                    clean[key] = number
                else:
                    text = str(raw)
                    if len(text) > 40: raise ValueError()
                    number = Decimal(text)
                    if not number.is_finite() or not Decimal(low) <= number <= Decimal(high): raise ValueError()
                    out = format(number.normalize(), 'f') if number != 0 else '0'
                    clean[key] = out
            except (ValueError, InvalidOperation):
                raise ValueError(f'{rule}.{key}: allowed range {low} to {high}') from None
        result[rule] = clean
    return result


def ratio(value, places=None):
    d = Decimal(value.numerator) / Decimal(value.denominator)
    return format(d, f'.{places}f') if places is not None else format(d.normalize(), 'f') if d != 0 else '0'


def quote_of(trade):
    return Fraction(trade[1]) * Fraction(trade[2])


def side(trade):
    return 'SELL' if trade[6] else 'BUY'


def event(trade, symbol, role):
    return dict(event_id=VENUE + ':' + symbol + ':agg:' + str(trade[0]), event_type='AGG_TRADE', event_time=utc(trade[5]),
                symbol=symbol, price=trade[1], quantity=trade[2], quote_volume=ratio(quote_of(trade)), aggressor=side(trade),
                fills=trade[4] - trade[3] + 1, evidence_role=role, source=SOURCE, raw_api=trade)


def minute_stats(minute):
    trades = minute['trades']
    q = sum((quote_of(t) for t in trades), Fraction(0))
    return dict(count=len(trades), quote=q, first=Fraction(trades[0][1]) if trades else None,
                last=Fraction(trades[-1][1]) if trades else None)


def base_report(symbol, params, kind):
    rules = ['R14'] if kind == 'day' else ['R15', 'R18', 'R19']
    return dict(symbol=symbol, kind=kind, parameters={r: params[r] for r in rules}, data_kind=DATA_KIND,
                calculated_at=datetime.now(timezone.utc).isoformat(), coverage='Complete', errors=[], signals=[],
                new_alerts=0, existing_alerts=0,
                rules={r: dict(rule=r + '-' + VERSION, title=TITLES[r], parameters=params[r], analyzed=0, eligible=0, matched=0,
                               new_alerts=0, existing_alerts=0, excluded={}, largest=[], limitation=LIMITATIONS[r]) for r in rules})


def make_alert(report, rule, anchor_ms, stats, reason, events, dataset):
    params = report['rules'][rule]['parameters']
    return dict(id=digest([rule + '-' + VERSION, report['symbol'], anchor_ms, dataset, params]), rule=rule + '-' + VERSION,
                data_kind=DATA_KIND, reason=reason, coverage='Complete',
                execution=dict(execution_id='Trades ' + utc(anchor_ms)[11:16], event_time=utc(anchor_ms + MINUTE - 1), symbol=report['symbol']),
                parameters=params, statistics=stats, raw_events=events, ownership_evidence=[], dataset_version=dataset,
                scan_dataset_version=report['dataset_version'], source=SOURCE,
                limitation=LIMITATIONS[rule])


def _dataset(minutes):
    return digest([[m['open_ms'], m['first_id'], m['last_id'], len(m['trades'])] for m in minutes] +
                  [hashlib.sha256(json.dumps([m['trades'] for m in minutes], separators=(',', ':')).encode()).hexdigest()])


def analyze_minutes(symbol, minutes, value=None):
    """Evaluate R15/R18/R19 for every minute that has 20 baseline minutes before and 5 after."""
    params = parameters(value); report = base_report(symbol, params, 'minute')
    keys = [m['open_ms'] for m in minutes]
    if any(b - a != MINUTE for a, b in zip(keys, keys[1:])):
        report.update(coverage='Blocked', errors=['Missing trade minutes']); return report
    if len(minutes) < BASELINE + 1 + AFTER:
        report.update(coverage='Blocked', errors=['At least 26 consecutive trade minutes are required']); return report
    report.update(start_ms=keys[0], end_ms=keys[-1], period_start=utc(keys[BASELINE]), period_end=utc(keys[-AFTER - 1] + MINUTE - 1),
                  received_minutes=len(minutes), received_trades=sum(len(m['trades']) for m in minutes), dataset_version=_dataset(minutes))
    stats = [minute_stats(m) for m in minutes]
    obs = {r: [] for r in report['rules']}
    p15, p18, p19 = params['R15'], params['R18'], params['R19']
    F = lambda x: Fraction(str(x))

    def excl(rule, reason):
        report['rules'][rule]['excluded'][reason] = report['rules'][rule]['excluded'].get(reason, 0) + 1

    def candidate(rule, metric, st, matched, anchor, reason, events, window):
        r = report['rules'][rule]; r['eligible'] += 1; st['metric'] = ratio(metric); obs[rule].append((metric, st))
        if matched:
            r['matched'] += 1
            report['signals'].append(make_alert(report, rule, anchor, st, reason, events, _dataset(window)))

    for i in range(BASELINE, len(minutes) - AFTER):
        m, s = minutes[i], stats[i]; trades = m['trades']; anchor = m['open_ms']
        prior = stats[i - BASELINE:i]; minute_time = utc(anchor)
        for r in report['rules'].values(): r['analyzed'] += 1

        # R15 mirror prints: greedy non-overlapping adjacent pairs.
        if s['quote'] < F(p15['min_quote']) or not trades: excl('R15', 'below_minimum_quote')
        else:
            pairs, j = [], 0
            while j < len(trades) - 1:
                a, b = trades[j], trades[j + 1]
                if a[1] == b[1] and a[2] == b[2] and a[6] != b[6] and abs(b[5] - a[5]) <= p15['pair_ms']:
                    pairs.append((a, b)); j += 2
                else: j += 1
            pq = sum((quote_of(a) + quote_of(b) for a, b in pairs), Fraction(0)); share = pq / s['quote']
            st = dict(minute=minute_time, trades=s['count'], quote_volume=ratio(s['quote'], 2), pairs=len(pairs),
                      pair_quote=ratio(pq, 2), pair_share=ratio(share, 4))
            events = [event(t, symbol, 'mirror_pair') for a, b in pairs[:40] for t in (a, b)]
            candidate('R15', share, st, len(pairs) >= p15['min_pairs'] and share >= F(p15['pair_share']), anchor,
                      'Mirror pairs: ' + str(len(pairs)) + ' · ' + ratio(share * 100, 1) + '% of minute volume', events, minutes[i:i + 1])

        # R18 momentum ignition.
        normal = median([x['quote'] for x in prior])
        if s['quote'] < F(p18['min_quote']) or not trades: excl('R18', 'below_minimum_quote')
        elif normal <= 0: excl('R18', 'zero_baseline')
        else:
            buy = sum((quote_of(t) for t in trades if not t[6]), Fraction(0)); sell = s['quote'] - buy
            dominant = 'BUY' if buy >= sell else 'SELL'; dom_share = max(buy, sell) / s['quote']
            sweeps = [t for t in trades if side(t) == dominant and t[4] - t[3] + 1 >= p18['sweep_fills']]
            # The push is measured to the extreme price reached in the minute: ignition often spikes and
            # partly reverts inside the same minute, so open→close would hide it (found by injection tests).
            prices = [Fraction(t[1]) for t in trades]
            peak = max(prices) if dominant == 'BUY' else min(prices)
            move = (peak - s['first']) * 100 / s['first']; signed = move if dominant == 'BUY' else -move
            after = [x for x in stats[i + 1:i + 1 + AFTER] if x['last'] is not None]
            end_price = after[-1]['last'] if after else s['last']
            reversion = (peak - end_price) / (peak - s['first']) if peak != s['first'] else Fraction(0)
            multiple = s['quote'] / normal
            st = dict(minute=minute_time, quote_volume=ratio(s['quote'], 2), baseline_median_quote=ratio(normal, 2),
                      volume_multiple=ratio(multiple, 3), dominant_side=dominant, dominant_share=ratio(dom_share, 4),
                      sweeps=len(sweeps), max_fills=max((t[4] - t[3] + 1 for t in trades), default=0),
                      move_percent=ratio(move, 4), peak_price=ratio(peak), reversion_share=ratio(reversion, 4), price_after=ratio(end_price))
            matched = (len(sweeps) >= p18['min_sweeps'] and dom_share >= F(p18['side_share']) and signed >= F(p18['move_percent'])
                       and multiple >= F(p18['volume_multiple']) and reversion >= F(p18['reversion_share']))
            events = [event(t, symbol, 'sweep') for t in sweeps[:60]]
            candidate('R18', multiple, st, matched, anchor,
                      'Aggressor ' + dominant + ' · level sweeps: ' + str(len(sweeps)) + ' · move ' + ratio(move, 3) + '% · volume ' +
                      ratio(multiple, 2) + 'x median · reversion ' + ratio(reversion * 100, 0) + '% in 5 min', events, minutes[i:i + 1 + AFTER])

        # R19 painting the tape.
        normal_count = median([Fraction(x['count']) for x in prior])
        if s['count'] < p19['min_trades']: excl('R19', 'below_minimum_trades')
        elif normal_count <= 0: excl('R19', 'zero_baseline')
        else:
            tiny = [t for t in trades if quote_of(t) < F(p19['tiny_quote'])]; tiny_share = Fraction(len(tiny), s['count'])
            change = abs(s['last'] - s['first']) * 100 / s['first']; multiple = Fraction(s['count']) / normal_count
            st = dict(minute=minute_time, trades=s['count'], baseline_median_trades=ratio(normal_count), count_multiple=ratio(multiple, 3),
                      tiny_trades=len(tiny), tiny_share=ratio(tiny_share, 4), change_percent=ratio(change, 4), quote_volume=ratio(s['quote'], 2))
            matched = (multiple >= F(p19['count_multiple']) and tiny_share >= F(p19['tiny_share']) and change <= F(p19['max_change_percent']))
            events = [event(t, symbol, 'tiny_trade') for t in tiny[:60]]
            candidate('R19', multiple, st, matched, anchor,
                      'Trades: ' + str(s['count']) + ' · ' + ratio(multiple, 2) + 'x median · tiny ' + ratio(tiny_share * 100, 0) +
                      '% · price change ' + ratio(change, 4) + '%', events, minutes[i:i + 1])
    for rule in report['rules']:
        report['rules'][rule]['largest'] = [st for _, st in sorted(obs[rule], key=lambda x: x[0], reverse=True)[:10]]
    return report


BENFORD = [math.log10(1 + 1 / d) for d in range(1, 10)]


def _mantissa_digits(qty):
    """Significant digits of a positive decimal string without leading/trailing zeros."""
    digits = qty.replace('.', '').lstrip('0').rstrip('0')
    return digits


def size_profile(trades):
    first = [0] * 9; round_hits = neighbors = 0
    for t in trades:
        digits = _mantissa_digits(t[2])
        if not digits: continue
        first[int(digits[0]) - 1] += 1
        if len(digits) == 1: round_hits += 1
        elif len(digits) == 2 and digits[1] in '19': neighbors += 1   # x.1 / x.9 mantissas next to a round size
    return first, round_hits, neighbors


def analyze_day(symbol, day_start_ms, minutes, value=None):
    params = parameters(value); report = base_report(symbol, params, 'day'); p = params['R14']
    expected = [day_start_ms + i * MINUTE for i in range(1440)]
    if [m['open_ms'] for m in minutes] != expected:
        report.update(coverage='Blocked', errors=['Daily statistics need all 1440 trade minutes of the UTC day']); return report
    trades = [t for m in minutes for t in m['trades']]
    report.update(day=utc(day_start_ms)[:10], start_ms=day_start_ms, end_ms=expected[-1], received_minutes=1440,
                  received_trades=len(trades), dataset_version=_dataset(minutes))
    rule = report['rules']['R14']; rule['analyzed'] = 1
    if len(trades) < p['min_trades']:
        rule['excluded']['below_minimum_trades'] = 1; return report
    first, round_hits, neighbors = size_profile(trades); n = sum(first)
    shares = [c / n for c in first]
    mad = sum(abs(a - b) for a, b in zip(shares, BENFORD)) / 9
    chi2 = sum((c - n * e) ** 2 / (n * e) for c, e in zip(first, BENFORD))
    half = chi2 / 2; p_value = math.exp(-half) * sum(half ** k / math.factorial(k) for k in range(4))   # df = 8
    clustering = Fraction(round_hits * 2, neighbors) if neighbors else None
    stats = dict(day=report['day'], trades=len(trades), first_digit_counts=first, first_digit_shares=[round(x, 5) for x in shares],
                 benford_shares=[round(x, 5) for x in BENFORD], mad=round(mad, 5), chi2=round(chi2, 2), chi2_p_value=p_value,
                 round_size_trades=round_hits, neighbor_trades=neighbors,
                 clustering_ratio=ratio(clustering, 3) if clustering is not None else None)
    rule['eligible'] = 1; stats['metric'] = str(round(mad, 5)); rule['largest'] = [stats]
    # Too few round and near-round sizes means round sizes are simply not preferred: no clustering.
    no_cluster = round_hits + neighbors < 50 or (clustering is not None and clustering <= Fraction(p['clustering_max']))
    stats['clustering_evidence'] = 'insufficient_round_sizes' if round_hits + neighbors < 50 else 'measured'
    if mad >= float(p['mad_threshold']) and no_cluster:
        rule['matched'] = 1
        report['signals'].append(make_alert(report, 'R14', day_start_ms + 1439 * MINUTE, stats,
            'Day ' + report['day'] + ': first-digit MAD ' + str(round(mad, 4)) + ' (threshold ' + p['mad_threshold'] + '), round-size clustering ' +
            (stats['clustering_ratio'] + ' (≤ ' + p['clustering_max'] + ')' if stats['clustering_evidence'] == 'measured' else 'almost no round sizes')
            , [], report['dataset_version']))
    return report
