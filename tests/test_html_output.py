"""Comments, true/false attributes and HTML5Layout."""
import faulthandler
from html.parser import HTMLParser
import unittest
from typing import Any

from ophinode import (
    Br, Code, Comment, Div, Expandable, HTML5Page, Img, Input, Meta, P,
    Pre, Span, Svg, SvgScript, SvgStyle, Textarea, Title, render_nodes,
    render_page,
)
from ophinode.exceptions.nodes import InvalidCommentError

def render(node, **kwargs):
    return render_nodes(node, auto_newline=False, **kwargs)

class Text(Expandable):
    def __init__(self, text):
        self.text = text

    def expand(self, context):
        return [self.text]

class CommentTest(unittest.TestCase):
    def test_content_is_written_as_is_on_every_route(self):
        text = '#include virtual="/a?x=1&y=2" '
        for route, content in (
            ("str", text),
            ("list", [text]),
            ("generator", (x for x in [text])),
            ("callable", lambda context: text),
            ("Expandable", Text(text)),
        ):
            with self.subTest(route=route):
                self.assertEqual(
                    render(Comment(content)), "<!--{}-->".format(text)
                )

    def test_double_hyphens_are_allowed(self):
        self.assertEqual(render(Comment(" a -- b ")), "<!-- a -- b -->")

    def test_text_that_would_break_the_comment_raises(self):
        for text in (">x", "->x", "a<!--b", "a-->b", "a--!>b", "x<!-"):
            for escaping in (True, False):
                with self.subTest(text=text, escaping=escaping):
                    with self.assertRaises(InvalidCommentError):
                        render(
                            Comment(text),
                            escape_ampersands=escaping,
                            escape_tag_delimiters=escaping,
                        )

    def test_text_is_checked_after_it_is_joined(self):
        with self.assertRaises(InvalidCommentError):
            render(Comment("a--", lambda context: ">b"))

class TrueFalseAttributeTest(unittest.TestCase):
    def test_aria_and_draggable(self):
        self.assertEqual(
            render(Div(aria_hidden=True, aria_expanded=False, draggable=True)),
            '<div aria-expanded="false" aria-hidden="true" '
            'draggable="true"></div>',
        )

    def test_other_true_false_attributes(self):
        # False used to leave these out, so the element inherited the
        # setting (e.g. spellchecking stayed on)
        for name in ("contenteditable", "spellcheck", "writingsuggestions"):
            with self.subTest(name=name):
                self.assertEqual(
                    render(Div({name: False})),
                    '<div {}="false"></div>'.format(name),
                )
                self.assertEqual(
                    render(Div({name: True})),
                    '<div {}="true"></div>'.format(name),
                )
        # other values are written as given
        self.assertEqual(
            render(Div(contenteditable="plaintext-only")),
            '<div contenteditable="plaintext-only"></div>',
        )

    def test_none_still_leaves_them_out(self):
        self.assertEqual(render(Div(aria_hidden=None)), "<div></div>")

    def test_boolean_attributes_are_unchanged(self):
        self.assertEqual(
            render(Input(disabled=True, required=False)), "<input disabled>"
        )

class AttributeParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.attributes = {}

    def handle_starttag(self, tag, attrs):
        self.attributes.update(attrs)

def parsed_attributes(html):
    parser = AttributeParser()
    parser.feed(html)
    parser.close()
    return parser.attributes

class AttributeNewlineTest(unittest.TestCase):
    def test_indentation_does_not_change_values(self):
        # nested elements are indented, and a newline written as is
        # would be indented along with the tag around it
        # the reference is written even when "&" is not escaped
        html = render_nodes(Div(Div(Input(
            value="a\nb", title='{\n  "x": 1\n}', escape_ampersands=False
        ))))
        self.assertIn('value="a&#10;b"', html)
        self.assertEqual(
            parsed_attributes(html),
            {"value": "a\nb", "title": '{\n  "x": 1\n}'},
        )

    def test_carriage_returns_become_newlines_like_in_parsers(self):
        for value in ("a\r\nb", "a\rb"):
            with self.subTest(value=value):
                self.assertEqual(
                    render(Input(value=value)), '<input value="a&#10;b">'
                )

class LeadingNewlineTest(unittest.TestCase):
    """Parsers drop one newline right after <pre> and <textarea>."""

    def test_a_newline_is_added_to_keep_the_content_s_own(self):
        for element, tag in ((Pre, "pre"), (Textarea, "textarea")):
            for route, content in (
                ("str", "\nline"),
                ("list", ["\n", "line"]),
                ("callable", lambda context: "\nline"),
            ):
                with self.subTest(tag=tag, route=route):
                    for auto_newline in (True, False):
                        self.assertEqual(
                            render_nodes(
                                element(content), auto_newline=auto_newline
                            ),
                            "<{0}>\n\nline</{0}>".format(tag),
                        )

    def test_other_content_is_unchanged(self):
        for node, expected in (
            (Pre("line\n"), "<pre>line\n</pre>"),
            (Pre(""), "<pre></pre>"),
            (Pre(Span("\nx")), "<pre><span>\nx</span></pre>"),
            (Pre(Code("\nx")), "<pre><code>\nx</code></pre>"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(render(node), expected)

class SvgCodeTest(unittest.TestCase):
    def test_svg_script_and_style_are_not_reformatted(self):
        self.assertEqual(
            render_nodes(Div(Svg(
                SvgStyle("text {\n  fill: red;\n}"),
                SvgScript("const s = `a\nb`; if (a < b) {}"),
            ))),
            "<div>\n  <svg>\n    <style>text {\n  fill: red;\n}</style>\n"
            "    <script>const s = `a\nb`; if (a &lt; b) {}</script>\n"
            "  </svg>\n</div>",
        )

    def test_svg_text_gets_no_whitespace(self):
        from ophinode import Circle, Text, TextPath, Tspan
        self.assertEqual(
            render_nodes(Svg(
                Text("H", Tspan("2", dy="5"), "O"),
                Text(TextPath("along", href="#p")),
                Circle(r=1),
            )),
            '<svg>\n  <text>H<tspan dy="5">2</tspan>O</text>\n'
            '  <text><textPath href="#p">along</textPath></text>\n'
            '  <circle r="1"></circle>\n</svg>',
        )

class DateTimeTextTest(unittest.TestCase):
    """HTML allows at most three digits after the seconds."""

    def test_microseconds_are_written_as_milliseconds(self):
        import datetime
        utc = datetime.timezone.utc
        moment = datetime.datetime(2026, 12, 6, 14, 30, 5, 123456, utc)
        text = "2026-12-06 14:30:05.123+00:00"
        for route, node, expected in (
            ("attribute", Div(title=moment), '<div title="{}"></div>'),
            ("class list", Div(cls=["a", moment]), '<div class="a {}"></div>'),
            ("content", P(moment), "<p>{}</p>"),
            ("script", SvgScript(moment), "<script>{}</script>"),
        ):
            with self.subTest(route=route):
                self.assertEqual(render(node), expected.format(text))
        self.assertEqual(
            render(P(datetime.time(12, 0, 0, 500000))), "<p>12:00:00.500</p>"
        )

    def test_values_without_microseconds_are_unchanged(self):
        import datetime
        for value, expected in (
            (datetime.datetime(2026, 12, 6, 14, 30), "2026-12-06 14:30:00"),
            (datetime.date(2026, 12, 6), "2026-12-06"),
            (datetime.time(9, 5), "09:05:00"),
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    render(P(value)), "<p>{}</p>".format(expected)
                )

class MappingContentTest(unittest.TestCase):
    """A dict sets attributes only when passed directly to an element."""

    def test_direct_mappings_set_attributes(self):
        import types
        self.assertEqual(
            render(Div({"class": "x"}, types.MappingProxyType({"id": "a"}))),
            '<div id="a" class="x"></div>',
        )
        self.assertEqual(
            render(Img(types.MappingProxyType({"src": "a"}))), '<img src="a">'
        )

    def test_mappings_in_content_raise(self):
        from ophinode.exceptions.rendering import NonRenderableNodeError
        for route, make in (
            ("list", lambda: Div([{"class": "x"}, "t"])),
            ("callable", lambda: Div(lambda context: {"class": "x"})),
            ("children=", lambda: Div(children=[{"class": "x"}])),
            # given as children= itself, it used to be iterated, which
            # wrote its keys as text
            ("children= itself", lambda: Div(children={"class": "x"})),
            ("script", lambda: SvgScript([{"a": 1}])),
            ("comment", lambda: Comment(lambda context: {"a": 1})),
        ):
            with self.subTest(route=route):
                with self.assertRaisesRegex(
                    NonRenderableNodeError, "passed directly to an element"
                ):
                    render(make())

class ChildrenArgumentTest(unittest.TestCase):
    def test_text_is_one_child(self):
        self.assertEqual(render(Div(children="a<b")), render(Div("a<b")))

    def test_bytes_raise_like_other_content(self):
        # they used to be iterated, which wrote their byte values
        from ophinode.exceptions.rendering import NonRenderableNodeError
        for value in (b"ab", bytearray(b"ab"), memoryview(b"ab")):
            with self.subTest(type=type(value).__name__):
                with self.assertRaises(NonRenderableNodeError):
                    render(Div(children=value))

    def test_iterables_are_children(self):
        self.assertEqual(
            render(Div(children=(x for x in ("a", Span("b"))))),
            render(Div("a", Span("b"))),
        )

class EnumNumberTest(unittest.TestCase):
    def setUp(self):
        # IntFlag members are iterable since Python 3.11, which once made
        # rendering them loop forever; end the run instead of hanging
        faulthandler.dump_traceback_later(60, exit=True)

    def tearDown(self):
        faulthandler.cancel_dump_traceback_later()

    def test_int_enums_and_flags_are_written_as_numbers(self):
        import enum

        class Color(enum.IntEnum):
            RED = 1

        class Permission(enum.IntFlag):
            READ = 4
            WRITE = 2

        both = Permission.READ | Permission.WRITE
        for route, node, expected in (
            ("content", P(Color.RED, " ", Permission.READ, " ", both),
             "<p>1 4 6</p>"),
            ("attribute", Div(title=Color.RED, cls=["a", both]),
             '<div class="a 6" title="1"></div>'),
            ("script", SvgScript(both), "<script>6</script>"),
            ("comment", Comment(both), "<!--6-->"),
        ):
            with self.subTest(route=route):
                self.assertEqual(render(node), expected)

class VoidElementTest(unittest.TestCase):
    def test_content_raises_a_clear_type_error(self):
        for make, tag, type_name in (
            (lambda: Img("photo.png"), "img", "str"),
            (lambda: Br(None), "br", "NoneType"),
            (lambda: Input(Span("x")), "input", "SpanElement"),
        ):
            with self.subTest(tag=tag):
                with self.assertRaisesRegex(
                    TypeError,
                    "<{}> is a void element .* type {} was given".format(
                        tag, type_name
                    ),
                ):
                    make()

    def test_attributes_in_a_dict_still_work(self):
        self.assertEqual(
            render(Img({"src": "a.png"}, alt="")), '<img alt="" src="a.png">'
        )

    def test_subclass_that_only_sets_tag(self):
        # ClosedElement had no render_mode, so this raised AttributeError
        # once the element came after another node
        from ophinode import ClosedElement

        class Keygen(ClosedElement):
            tag = "keygen"

        self.assertEqual(
            render_nodes(Div(), Keygen()), "<div></div>\n<keygen>"
        )

class Page_(HTML5Page):
    def __init__(self, head=(), attributes=None):
        self._head = head
        self._attributes = attributes or {}

    def html_attributes(self, context):
        return self._attributes

    # head is content, or a function without arguments that makes it, so
    # that every build gets a new generator; type checkers cannot tell
    # what calling it returns, so the result is Any
    def head(self, context) -> Any:
        return self._head() if callable(self._head) else self._head

    def body(self, context):
        return P("é")

def render_html_page(page):
    return render_page(page, auto_newline=False)

class HTML5LayoutTest(unittest.TestCase):
    def test_charset_is_declared(self):
        self.assertEqual(
            render_html_page(Page_([Title("t")])),
            '<!doctype html><html><head><meta charset="utf-8"><title>t'
            '</title></head><body><p>é</p></body></html>',
        )

    def test_declared_charset_is_not_repeated(self):
        for name, head in (
            ("direct", lambda: Meta(charset="utf-8")),
            ("nested list", lambda: [Title("t"), [Meta(charset="utf-8")]]),
            ("generator", lambda: (x for x in [Meta(charset="utf-8")])),
            ("http-equiv", lambda: [Meta(
                {"http-equiv": "Content-Type"},
                content="text/html; charset=utf-8",
            )]),
        ):
            with self.subTest(name=name):
                output = render_html_page(Page_(head))
                self.assertEqual(output.count("<meta"), 1, output)

    def test_html_attributes_are_used_as_they_are(self):
        output = render_html_page(
            Page_(attributes={"lang": "en", "data_x": "1", "children": "c"})
        )
        self.assertIn(
            '<html children="c" data_x="1" lang="en"><head>', output
        )
        self.assertTrue(output.endswith("</body></html>"))

if __name__ == "__main__":
    unittest.main()
