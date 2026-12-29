"""Run a unittest suite with an explicit coverage requirement."""

import argparse
import sys
from typing import cast
import unittest


class EvidenceResult(unittest.TextTestResult):
    def __init__(self, stream, descriptions, verbosity, /):
        super().__init__(stream, descriptions, verbosity)
        self.passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", help="discovery directory, or dotted module name with --module")
    parser.add_argument("--module", action="store_true", help="load the named module instead of discovering files")
    parser.add_argument("-p", "--pattern", default="test*.py")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--require-all", action="store_true", help="treat skipped tests as unverified")
    args = parser.parse_args(argv)
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName(args.start) if args.module else loader.discover(args.start, pattern=args.pattern)
    runner = unittest.TextTestRunner(
        verbosity=2 if args.verbose else 1,
        resultclass=lambda stream, desc, verbosity: EvidenceResult(stream, desc, verbosity),
    )
    result = cast(EvidenceResult, runner.run(suite))
    if not result.wasSuccessful():
        return 1
    if result.passed == 0:
        print("NOT VERIFIED: no Python tests ran without skipping or failing.", file=sys.stderr)
        return 2
    if args.require_all and (result.skipped or result.expectedFailures):
        print("NOT VERIFIED: not every required Python test passed.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
