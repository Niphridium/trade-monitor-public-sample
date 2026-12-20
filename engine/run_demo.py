"""Run the trade rules on the synthetic tape and print one line per signal."""
import json
import sys

import generate
import trade_rules


def run():
    d1, d2 = generate.build_day1(), generate.build_day2()
    minute = trade_rules.analyze_minutes(generate.SYMBOL, d1)
    days = [trade_rules.analyze_day(generate.SYMBOL, generate.DAY1, d1),
            trade_rules.analyze_day(generate.SYMBOL, generate.DAY2, d2)]
    signals = minute['signals'] + [s for d in days for s in d['signals']]
    return minute, days, signals


if __name__ == '__main__':
    minute, days, signals = run()
    for s in signals:
        print(s['rule'], s['execution']['event_time'][:16], '|', s['reason'])
    if len(sys.argv) > 1:
        with open(sys.argv[1], 'w') as f:
            json.dump(dict(minute_report=minute, day_reports=days), f, indent=1, default=str)
