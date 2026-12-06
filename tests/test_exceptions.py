"""Exceptions are part of the public API."""
import inspect
import unittest

import ophinode
import ophinode.exceptions

class ExceptionExportTest(unittest.TestCase):
    def test_every_exception_can_be_imported_from_ophinode(self):
        classes = [
            (name, value)
            for name, value in vars(ophinode.exceptions).items()
            if inspect.isclass(value) and issubclass(value, BaseException)
        ]
        self.assertTrue(classes)
        for name, value in classes:
            with self.subTest(name=name):
                self.assertIs(getattr(ophinode, name, None), value)
                self.assertIn(name, ophinode.__all__)

if __name__ == "__main__":
    unittest.main()
