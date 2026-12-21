"""Compare a private FR/NL queue with independently annotated, pinned Word spans."""

import argparse
import json
from pathlib import Path

from application.litigation.luna_measurement import score_reviewed_spans


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("queue", type=Path)
    parser.add_argument("labels", type=Path)
    args = parser.parse_args()
    queue = json.loads(args.queue.read_text(encoding="utf-8"))
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    print(json.dumps(score_reviewed_spans(queue, labels), sort_keys=True))


if __name__ == "__main__":
    main()
