"""Internal runner for one trusted unittest case in a disposable tree."""
import importlib
import json
from pathlib import Path
import sys
from traceback import walk_tb
from types import FunctionType
import unittest


class Observation(unittest.TestResult):
    def __init__(self, test_id, message, method_code):
        super().__init__()
        self.test_id = test_id
        self.message = message
        self.method_code = method_code
        self.successes = 0
        self.assertions = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.successes += test.id() == self.test_id

    def addFailure(self, test, err):
        super().addFailure(test, err)
        if test.id() == self.test_id and err[0] is AssertionError and str(err[1]) == self.message:
            self.assertions += any(frame.f_code is self.method_code for frame, _ in walk_tb(err[2]))

    def verdict(self):
        if self.testsRun != 1 or (self.errors or self.skipped or self.expectedFailures or self.unexpectedSuccesses):
            return 'not_verified'
        if self.successes == 1 and not self.failures:
            return 'pass'
        if self.assertions == 1 and len(self.failures) == 1 and not self.successes:
            return 'expected_assertion'
        return 'not_verified'


def observe(root, relative_file, test_id, message):
    sys.path.insert(0, str(root))
    module_name, class_name, method = test_id.rsplit('.', 2)
    try:
        module = importlib.import_module(module_name)
    except (ImportError, SyntaxError):
        return 'not_verified'
    source = getattr(module, '__file__', None)
    if not source or Path(source).resolve() != (root / relative_file).resolve():
        return 'not_verified'
    case = getattr(module, class_name, None)
    if not isinstance(case, type) or not issubclass(case, unittest.TestCase) or case.__module__ != module_name:
        return 'not_verified'
    function = getattr(case, method, None)
    if not method.startswith(unittest.defaultTestLoader.testMethodPrefix) or not isinstance(function, FunctionType):
        return 'not_verified'
    result = Observation(test_id, message, function.__code__)
    unittest.TestSuite((case(method),)).run(result)
    return result.verdict()


def main():
    result_path, relative_file, test_id, message = sys.argv[1:]
    verdict = observe(Path.cwd(), relative_file, test_id, message)
    with open(result_path, 'x', encoding='utf-8') as output:
        json.dump(verdict, output)


if __name__ == '__main__':
    main()
