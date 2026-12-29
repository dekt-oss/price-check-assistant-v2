"""Build the public bid detail snapshot from the owner's unified ledger."""

import argparse
import json
from pathlib import Path

from purchase_price.scripts.build_unified_ledger import publish_file
from purchase_price.services import bid_detail


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    result = bid_detail.build(args.ledger, args.output)
    if args.publish:
        result['published'] = publish_file(args.output, prefix=bid_detail.PREFIX, schema=bid_detail.SCHEMA,
                                           state_name=bid_detail.STATE_NAME, rows=result['bidder_notices'],
                                           as_of=result['data_as_of'])
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
