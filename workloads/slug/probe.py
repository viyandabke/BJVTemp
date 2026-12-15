from __future__ import annotations

import argparse
import json

from slug import slugify


CASES = ("Hello, World!", "Crème brûlée", "already-a-slug")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--predicate", required=True, choices=("slug.idempotent", "slug.ascii_only"))
    args = parser.parse_args(argv)
    if args.predicate == "slug.idempotent":
        failures = [text for text in CASES if slugify(slugify(text)) != slugify(text)]
    else:
        failures = [text for text in CASES if not slugify(text).isascii()]
    holds = not failures
    print(json.dumps({"predicate": args.predicate, "holds": holds, "failures": failures}, sort_keys=True))
    return 0 if holds else 1


if __name__ == "__main__":
    raise SystemExit(main())
