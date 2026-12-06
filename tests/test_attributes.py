import datetime
import unittest

from ophinode import (
    A, Div, Input, Label, Meta, P, Script, Style, Textarea, Time, Title,
    render_nodes,
)
from ophinode.exceptions.nodes import InvalidAttributeValueError
from ophinode.exceptions import InvalidAttributeNameError

def render_attribute(name):
    return render_nodes(Div(attributes={name: "v"}), auto_newline=False)

class AttributeNameTest(unittest.TestCase):
    def test_invalid_names_are_rejected(self):
        for name in (
            "", "a b", "a\tb", "a\nb", "a\rb", "a\x0cb", "a\x00b", "a\x7fb",
            "a\x85b", 'a"b', "a'b", "a<b", "a>b", "a/b", "a=b",
            "a\ufdd0", "a\uffff", "a\U0010fffe",
        ):
            with self.subTest(name=name):
                with self.assertRaises(InvalidAttributeNameError):
                    render_attribute(name)

    def test_whitespace_cannot_add_another_attribute(self):
        with self.assertRaises(InvalidAttributeNameError):
            render_attribute("x\tonclick")

    def test_valid_names_are_accepted(self):
        for name in (
            "id", "data-x", "aria-label", "xml:lang", "@click", ":href",
            "x-on:click.prevent", "[prop]", "(event)", "#ref",
            "data-\u00e9t\u00e9",
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    render_attribute(name), '<div {}="v"></div>'.format(name)
                )

class AttributeValueTest(unittest.TestCase):
    def render(self, **attributes):
        return render_nodes(Input(**attributes), auto_newline=False)

    def test_none_and_false_leave_the_attribute_out(self):
        self.assertEqual(self.render(value=None), "<input>")
        self.assertEqual(self.render(disabled=False), "<input>")
        self.assertEqual(
            self.render(value=None, hidden=None, type="text"),
            '<input type="text">',
        )

    def test_true_renders_an_attribute_without_a_value(self):
        self.assertEqual(self.render(required=True), "<input required>")

    def test_other_values_are_rendered(self):
        self.assertEqual(self.render(value=""), '<input value="">')
        self.assertEqual(self.render(value=0), '<input value="0">')

class KeywordAttributeNameTest(unittest.TestCase):
    def render(self, node):
        return render_nodes(node, auto_newline=False)

    def test_underscores_become_hyphens(self):
        for keyword, name in (
            ("data_id", "data-id"),
            ("aria_label", "aria-label"),
            ("hx_get", "hx-get"),
            ("data_user_name", "data-user-name"),
        ):
            with self.subTest(keyword=keyword):
                # the values of a dict typed as just dict are Any, so type
                # checkers do not check "v" against every keyword
                attributes: dict = {keyword: "v"}
                self.assertEqual(
                    self.render(Div(**attributes)),
                    '<div {}="v"></div>'.format(name),
                )
        self.assertEqual(
            self.render(Meta(http_equiv="refresh", content="5")),
            '<meta content="5" http-equiv="refresh">',
        )

    def test_underscores_around_reserved_words_are_removed(self):
        for keyword, name in (("class_", "class"), ("_for", "for")):
            with self.subTest(keyword=keyword):
                # the values of a dict typed as just dict are Any, so type
                # checkers do not check "v" against every keyword
                attributes: dict = {keyword: "v"}
                self.assertEqual(
                    self.render(Div(**attributes)),
                    '<div {}="v"></div>'.format(name),
                )

    def test_existing_shortcuts_still_work(self):
        self.assertEqual(
            self.render(Label("x", html_for="a", cls="c")),
            '<label class="c" for="a">x</label>',
        )

    def test_names_in_dicts_are_used_as_is(self):
        self.assertEqual(
            self.render(Div({"my_attr": 1}, attributes={"other_attr": 2})),
            '<div my_attr="1" other_attr="2"></div>',
        )

class AttributeValueTypeTest(unittest.TestCase):
    def render(self, node):
        return render_nodes(node, auto_newline=False)

    def test_numbers_dates_and_times_are_written_as_text(self):
        self.assertEqual(
            self.render(Input(value=3.5, max=10)),
            '<input max="10" value="3.5">',
        )
        self.assertEqual(
            self.render(Time("t", datetime=datetime.date(2026, 1, 2))),
            '<time datetime="2026-01-02">t</time>',
        )

    def test_class_list_is_joined_with_spaces(self):
        self.assertEqual(
            self.render(Div(cls=["btn", "primary"])),
            '<div class="btn primary"></div>',
        )
        self.assertEqual(
            self.render(Div(cls=("btn", False and "active", None, ""))),
            '<div class="btn"></div>',
        )
        # no item left: the attribute is left out
        self.assertEqual(self.render(Div(cls=[None])), "<div></div>")

    def test_other_values_raise(self):
        for node in (
            Div(style={"color": "red"}),
            Div(data_x=object()),
            Div(rel=["a", "b"]),    # lists are only joined for class
            Div(cls=["a", object()]),
        ):
            with self.subTest(attributes=node.attributes):
                with self.assertRaises(InvalidAttributeValueError):
                    self.render(node)

class AmpersandEscapingTest(unittest.TestCase):
    def render(self, node):
        return render_nodes(node, auto_newline=False)

    def test_ampersands_are_escaped_by_default(self):
        self.assertEqual(
            self.render(P("&copy; R&D")), "<p>&amp;copy; R&amp;D</p>"
        )
        self.assertEqual(
            self.render(A("x", href="/?a=1&copy=2")),
            '<a href="/?a=1&amp;copy=2">x</a>',
        )
        self.assertEqual(self.render(Title("Q&A")), "<title>Q&amp;A</title>")
        self.assertEqual(
            self.render(Textarea("a&b")), "<textarea>a&amp;b</textarea>"
        )

    def test_script_and_style_content_is_not_escaped(self):
        # but their attributes are
        self.assertEqual(
            self.render(Script("a && b", src="/a.js?x=1&y=2")),
            '<script src="/a.js?x=1&amp;y=2">a && b</script>',
        )
        self.assertEqual(
            self.render(Style('a::after { content: "&" }')),
            '<style>a::after { content: "&" }</style>',
        )

    def test_opting_out(self):
        self.assertEqual(
            self.render(P("&nbsp;").escape_ampersands(False)),
            "<p>&nbsp;</p>",
        )
        self.assertEqual(
            render_nodes(P("&nbsp;"), escape_ampersands=False,
                         auto_newline=False),
            "<p>&nbsp;</p>",
        )

class ElementEscapingScopeTest(unittest.TestCase):
    """An element's escape settings apply to all of its own text."""

    def render(self, node):
        return render_nodes(node, auto_newline=False)

    def test_every_route_follows_the_element(self):
        from ophinode import Expandable, TextNode

        class Component(Expandable):
            def expand(self, context):
                return "&nbsp;"

        for route, content in (
            ("str", "&nbsp;"),
            ("list", ["&nbsp;"]),
            ("nested list", [["&nbsp;"]]),
            ("generator", (x for x in ["&nbsp;"])),
            ("callable", lambda context: "&nbsp;"),
            ("Expandable", Component()),
            ("TextNode", TextNode("&nbsp;")),
        ):
            with self.subTest(route=route):
                self.assertEqual(
                    self.render(P(content, escape_ampersands=False)),
                    "<p>&nbsp;</p>",
                )

    def test_method_form(self):
        self.assertEqual(
            self.render(P(["&nbsp;"]).escape_ampersands(False)),
            "<p>&nbsp;</p>",
        )

    def test_nested_elements_use_their_own_settings(self):
        from ophinode import Span
        self.assertEqual(
            self.render(
                P("&nbsp;", Span("&nbsp;"), ["&nbsp;"], escape_ampersands=False)
            ),
            "<p>&nbsp;<span>&amp;nbsp;</span>&nbsp;</p>",
        )

    def test_text_node_settings_win_and_shared_nodes_are_not_changed(self):
        from ophinode import TextNode
        explicit = TextNode("&x;", escape_ampersands=True)
        self.assertEqual(
            self.render(P(explicit, escape_ampersands=False)),
            "<p>&amp;x;</p>",
        )
        shared = TextNode("&nbsp;")
        self.render(P(shared, escape_ampersands=False))
        self.assertEqual(self.render(P(shared)), "<p>&amp;nbsp;</p>")

if __name__ == "__main__":
    unittest.main()
