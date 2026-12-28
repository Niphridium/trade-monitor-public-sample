"""Run the order rules on the synthetic order log and print one line per signal."""
import json
import sys

import generate_orders
import order_rules

if __name__ == '__main__':
    report = order_rules.analyze_orders(generate_orders.SYMBOL, generate_orders.build_log())
    for s in report['signals']:
        print(s['rule'], s['event_time'][:16], '|', s['reason'])
    if len(sys.argv) > 1:
        with open(sys.argv[1], 'w') as f:
            json.dump(report, f, indent=1)
