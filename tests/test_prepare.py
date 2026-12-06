import unittest
from typing import cast

from ophinode import *
from ophinode.builder.build_context import BuildContext
from ophinode.nodes.base import prepare_nodes
from ophinode.exceptions.nodes import UnpreparedNodesWarning

EVENTS: list = []

class Probe(Expandable, Preparable):
    def __init__(self, name):
        self.name = name

    def prepare(self, context):
        EVENTS.append(("prepare", self.name, context.current_page_path))

    def expand(self, context):
        EVENTS.append(("expand", self.name, context.current_page_path))
        return [self.name]

class Heading(Expandable, Preparable):
    """Registers itself during preparation, for a table of contents."""
    def __init__(self, text):
        self.text = text

    def prepare(self, context):
        context.page_data.setdefault("headings", []).append(self.text)

    def expand(self, context):
        return H2(self.text)

class TableOfContents(Expandable):
    def expand(self, context):
        return Ul([Li(t) for t in context.page_data.get("headings", [])])

class ListLayout(Layout):
    def build(self, page, context):
        return page.nodes

class GeneratorLayout(Layout):
    def build(self, page, context):
        return (node for node in page.nodes)

class NodesPage(Page):
    def __init__(self, nodes, layout=None):
        self.nodes = nodes
        self._layout = layout

    @property
    def layout(self):
        return self._layout

def build(pages, layout=None):
    site = Site({
        "default_layout": layout or ListLayout(),
        "auto_write_exported_site_build_files": False,
    })
    for path, page in pages:
        site.add_page(path, page)
    return site.build_site()

def prepared():
    return [name for kind, name, _ in EVENTS if kind == "prepare"]

class PrepareTest(unittest.TestCase):
    def setUp(self):
        EVENTS.clear()

    def test_prepared_wherever_it_is(self):
        cases = {
            "top level": lambda: [Probe("p")],
            "child of element": lambda: [Div(Probe("p"))],
            "list in element": lambda: [Div([Probe("p")])],
            "nested lists": lambda: [[Div(([Probe("p")],))]],
            "in comment": lambda: [Comment(Probe("p"))],
            "generator child": lambda: [Div(Probe(x) for x in ["p"])],
        }
        for name, nodes in cases.items():
            with self.subTest(name):
                EVENTS.clear()
                build([("/", NodesPage(nodes()))])
                self.assertEqual(prepared(), ["p"])

    def test_render_html_children(self):
        render_html(Body(Probe("p")))
        self.assertEqual(prepared(), ["p"])

    def test_document_order_and_once_each(self):
        build([("/", NodesPage([
            Probe("a"),
            Div(Probe("b"), [Probe("c"), Span(Probe("d"))]),
            Probe("e"),
        ]))])
        self.assertEqual(prepared(), ["a", "b", "c", "d", "e"])

    def test_prepare_stage_runs_before_expansion(self):
        build([("/", NodesPage([Probe("a"), Div(Probe("b"))]))])
        self.assertEqual(
            [(kind, name) for kind, name, _ in EVENTS],
            [("prepare", "a"), ("prepare", "b"),
             ("expand", "a"), ("expand", "b")],
        )

    def test_current_page_is_set(self):
        build([
            ("/one.html", NodesPage([Probe("a")])),
            ("/two.html", NodesPage([Probe("b")])),
        ])
        self.assertEqual(
            [(name, path) for kind, name, path in EVENTS if kind == "prepare"],
            [("a", "/one.html"), ("b", "/two.html")],
        )

    def test_generator_from_layout_is_prepared_and_expanded(self):
        context = build(
            [("/", NodesPage([Probe("a"), Probe("b")]))],
            layout=GeneratorLayout(),
        )
        self.assertEqual(prepared(), ["a", "b"])
        self.assertEqual(context.get_exported_file("/index.html"), "ab")

    def test_table_of_contents_before_headings(self):
        nodes = [
            TableOfContents(),
            Heading("Intro"),
            Div(Heading("Usage")),
        ]
        html = build([("/", NodesPage(nodes))]).get_exported_file("/index.html")
        self.assertLess(html.index("<ul>"), html.index("<h2>"))
        for text in ("Intro", "Usage"):
            self.assertIn("<li>\n    {}\n  </li>".format(text), html)

    def test_prepare_nodes_skips_what_it_cannot_prepare(self):
        generator = (Probe(x) for x in ["g"])
        # a generator is reported, because Preparables in it are missed
        with self.assertWarns(UnpreparedNodesWarning):
            prepare_nodes(
                ["text", b"bytes", lambda context: Probe("c"), generator],
                # nothing here is prepared, so the context is not used
                context=cast(BuildContext, None),
            )
        self.assertEqual(prepared(), [])
        # the generator was not consumed
        self.assertEqual([p.name for p in generator], ["g"])

if __name__ == "__main__":
    unittest.main()
