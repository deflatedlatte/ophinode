import datetime
import decimal
import fractions
import unittest

from ophinode import Div, P, Li, B, Br, Time, render_nodes
from ophinode.exceptions.rendering import NonRenderableNodeError

def render(node):
    return render_nodes(node, auto_newline=False)

class ChildValueTest(unittest.TestCase):
    def test_numbers_are_rendered_as_text(self):
        self.assertEqual(render(P("Count: ", 5)), "<p>Count: 5</p>")
        self.assertEqual(render(P(3.5)), "<p>3.5</p>")
        self.assertEqual(render(P(decimal.Decimal("1.50"))), "<p>1.50</p>")
        self.assertEqual(render(P(fractions.Fraction(1, 3))), "<p>1/3</p>")

    def test_dates_and_times_are_rendered_as_text(self):
        self.assertEqual(
            render(Time(datetime.date(2026, 1, 2))), "<time>2026-01-02</time>"
        )
        self.assertEqual(
            render(Time(datetime.datetime(2026, 1, 2, 3, 4, 5))),
            "<time>2026-01-02 03:04:05</time>",
        )
        self.assertEqual(
            render(Time(datetime.time(3, 4))), "<time>03:04:00</time>"
        )
        self.assertEqual(
            render(Time(datetime.time(3, 4, 5, 600000))),
            "<time>03:04:05.600</time>",
        )

    def test_none_and_booleans_render_nothing(self):
        self.assertEqual(render(P("[", None, True, False, "]")), "<p>[]</p>")
        # conditional children
        self.assertEqual(render(Li("x", False and B("new"))), "<li>x</li>")
        self.assertEqual(
            render(Li("x", True and B("new"))), "<li>x<b>new</b></li>"
        )

    def test_other_values_raise(self):
        for value in (b"bytes", bytearray(b"x"), object(), datetime.timedelta(1)):
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    NonRenderableNodeError, type(value).__name__
                ):
                    render(Div(value))

    def test_class_instead_of_instance_raises_with_a_hint(self):
        with self.assertRaisesRegex(
            NonRenderableNodeError, r"did you mean LineBreakElement\(\)\?"
        ):
            render(Div(Br))

if __name__ == "__main__":
    unittest.main()
