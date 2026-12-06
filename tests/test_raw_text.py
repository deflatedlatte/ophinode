"""Content of script and style elements and CDATA sections.

Browsers do not decode character references in these, so their content
must never be escaped, however it is given to the element.
"""
import json
import unittest

from ophinode import (
    B, Br, CDATASection, Expandable, Script, Style, Svg, SvgScript,
    TextNode, render_nodes,
)
from ophinode.exceptions.rendering import NonRenderableNodeError

JS = "if (a < b && c > d) {}"
CSS = "a > b::after { content: '&' }"

class Snippet(Expandable):
    def __init__(self, text):
        self.text = text

    def expand(self, context):
        return [self.text[:5], self.text[5:]]

def content_routes(text):
    """Every way text can be given as content of an element."""
    return {
        "str": lambda: text,
        "list": lambda: [text],
        "nested list": lambda: [text[:3], [text[3:6], [text[6:]]]],
        "tuple": lambda: (text,),
        "generator": lambda: (x for x in [text]),
        "callable": lambda: (lambda context: text),
        "callable returning a list": lambda: (lambda context: [text]),
        "Expandable": lambda: Snippet(text),
        "TextNode": lambda: TextNode(text),
    }

def render(node):
    return render_nodes(node, auto_newline=False)

class RawTextTest(unittest.TestCase):
    def test_script_content_is_never_escaped(self):
        for route, make in content_routes(JS).items():
            with self.subTest(route=route):
                self.assertEqual(
                    render(Script(make())), "<script>{}</script>".format(JS)
                )

    def test_style_content_is_never_escaped(self):
        for route, make in content_routes(CSS).items():
            with self.subTest(route=route):
                self.assertEqual(
                    render(Style(make())), "<style>{}</style>".format(CSS)
                )

    def test_cdata_content_is_never_escaped(self):
        for route, make in content_routes(JS).items():
            with self.subTest(route=route):
                self.assertEqual(
                    render(CDATASection(make())),
                    "<![CDATA[{}]]>".format(JS),
                )

    def test_closing_sequences_are_neutralized_on_every_route(self):
        for route, make in content_routes("x = '</script><b>'").items():
            with self.subTest(element="script", route=route):
                self.assertEqual(
                    render(Script(make())),
                    "<script>x = '\\u003C/script><b>'</script>",
                )
        for route, make in content_routes("a {} </style><b>").items():
            with self.subTest(element="style", route=route):
                self.assertEqual(
                    render(Style(make())), "<style>a {} \\3C/style><b></style>"
                )
        self.assertEqual(
            render(CDATASection("x ]]> y")),
            "<![CDATA[x ]]]]><![CDATA[> y]]>",
        )

    def test_sequences_are_neutralized_in_any_letter_case(self):
        # tag names are not case sensitive, so each of these would end
        # the element (or start a nested script) if written as is; the
        # letters are kept as they were written
        for text, expected in (
            ("'</SCRIPT><b>'", "'\\u003C/SCRIPT><b>'"),
            ("'</Script>'", "'\\u003C/Script>'"),
            ("'<!--<SCRIPT>'", "'\\u003C!--\\u003CSCRIPT>'"),
            ("'<sCrIpT>'", "'\\u003CsCrIpT>'"),
        ):
            with self.subTest(element="script", text=text):
                self.assertEqual(
                    render(Script(text)),
                    "<script>{}</script>".format(expected),
                )
        for text, expected in (
            ("a {} </STYLE><b>", "a {} \\3C/STYLE><b>"),
            ("a {} </Style><b>", "a {} \\3C/Style><b>"),
        ):
            with self.subTest(element="style", text=text):
                self.assertEqual(
                    render(Style(text)), "<style>{}</style>".format(expected)
                )

    def test_json_content_stays_valid_json(self):
        # e.g. structured data, which is read with JSON.parse; \x3C is
        # not a valid escape in JSON, < is
        data = {"headline": "Why <script> and </SCRIPT> <!-- matter"}
        html = render(
            Script(json.dumps(data), type="application/ld+json")
        )
        prefix = '<script type="application/ld+json">'
        self.assertTrue(html.startswith(prefix))
        self.assertTrue(html.endswith("</script>"))
        content = html[len(prefix):-len("</script>")]
        self.assertNotIn("<", content)
        self.assertEqual(json.loads(content), data)

    def test_numbers_none_and_booleans(self):
        self.assertEqual(
            render(Script("x = ", 5, None, True, False, ";")),
            "<script>x = 5;</script>",
        )

    def test_svg_script_with_cdata(self):
        self.assertEqual(
            render(Svg(SvgScript(CDATASection("if (a && b<c) {}")))),
            "<svg><script><![CDATA[if (a && b<c) {}]]></script></svg>",
        )

    def test_explicit_escaping_and_attributes(self):
        self.assertEqual(
            render(Script("a && b", escape_ampersands=True)),
            "<script>a &amp;&amp; b</script>",
        )
        # attributes follow the usual escaping
        self.assertEqual(
            render(Script("a && b", src="/a.js?x=1&y=2")),
            '<script src="/a.js?x=1&amp;y=2">a && b</script>',
        )

    def test_content_that_is_not_text_raises(self):
        for node in (Script(B("x")), Script(Br), Script(b"x"), Style(object())):
            with self.subTest(node=node):
                with self.assertRaises(NonRenderableNodeError):
                    render(node)

if __name__ == "__main__":
    unittest.main()
