import unittest
import warnings

from ophinode import *
from ophinode.exceptions.nodes import UnpreparedNodesWarning

ITEMS = ["a", "b", "c"]
EXPECTED_LIST = render_nodes(Ul([Li(x) for x in ITEMS]))

class GeneratorExpandable(Expandable):
    def expand(self, context):
        return (Li(x) for x in ITEMS)

class GeneratorLayout(Layout):
    def build(self, page, context):
        return (node for node in [HTML5Doctype(), Html(Body(page.nav))])

class NavPage(Page):
    def __init__(self, nav):
        self.nav = nav

class IterableChildrenTest(unittest.TestCase):
    def test_generator_child(self):
        self.assertEqual(
            render_nodes(Ul(Li(x) for x in ITEMS)), EXPECTED_LIST
        )

    def test_other_iterables(self):
        for children in (
            map(Li, ITEMS),
            tuple(Li(x) for x in ITEMS),
            iter([Li(x) for x in ITEMS]),
        ):
            with self.subTest(children=type(children).__name__):
                self.assertEqual(render_nodes(Ul(children)), EXPECTED_LIST)

    def test_generator_of_strings(self):
        self.assertEqual(
            render_nodes(P(x for x in ITEMS)), render_nodes(P(*ITEMS))
        )

    def test_generator_from_callable(self):
        self.assertEqual(
            render_nodes(Ul(lambda context: (Li(x) for x in ITEMS))),
            EXPECTED_LIST,
        )

    def test_generator_from_expandable(self):
        self.assertEqual(
            render_nodes(Ul(GeneratorExpandable())), EXPECTED_LIST
        )

    def test_generator_in_comment_and_cdata(self):
        self.assertEqual(
            render_nodes(Comment(x for x in ITEMS)),
            render_nodes(Comment(*ITEMS)),
        )
        self.assertEqual(
            render_nodes(CDATASection(x for x in ITEMS)),
            render_nodes(CDATASection(*ITEMS)),
        )

    def test_generator_from_layout_and_shared_node(self):
        # one node with generator children, shared by two pages: both
        # pages must render the children, not just the first one
        nav = Ul(Li(x) for x in ITEMS)
        site = Site({
            "default_layout": GeneratorLayout(),
            "auto_write_exported_site_build_files": False,
        })
        site.add_page("/one.html", NavPage(nav))
        site.add_page("/two.html", NavPage(nav))
        context = site.build_site()
        for path in ("/one.html", "/two.html"):
            with self.subTest(path=path):
                html = context.get_exported_file(path)
                for x in ITEMS:
                    self.assertIn("<li>\n        {}\n      </li>".format(x), html)

class Probe(Expandable, Preparable):
    def __init__(self, log):
        self.log = log

    def prepare(self, context):
        self.log.append("prepare")

    def expand(self, context):
        self.log.append("expand")
        return "p"

class Container:
    """An iterable that is neither a list nor a tuple."""

    def __init__(self, items):
        self.items = items

    def __iter__(self):
        return iter(self.items)

class NestedLayout(Layout):
    def build(self, page, context):
        # a list holding a generator, which build_pages used to keep as is
        return [Div(), (node for node in page.nodes)]

class NodesPage(Page):
    def __init__(self, nodes):
        self.nodes = nodes

class NestedGeneratorTest(unittest.TestCase):
    """Generators nested inside lists or tuples, not only at the top."""

    def nested_cases(self):
        def gen():
            return (Li(x) for x in ITEMS)
        return {
            "Ul([gen])": lambda: Ul([gen()]),
            "Ul(children=[gen])": lambda: Ul(children=[gen()]),
            "Ul((gen,))": lambda: Ul((gen(),)),
            "Ul([[gen]])": lambda: Ul([[gen()]]),
            "Ul(gen of gens)": lambda: Ul(gen() for _ in range(1)),
        }

    def test_shared_node_renders_every_time(self):
        for name, make in self.nested_cases().items():
            with self.subTest(case=name):
                node = make()
                self.assertEqual(render_nodes(node), EXPECTED_LIST)
                self.assertEqual(render_nodes(node), EXPECTED_LIST)

    def test_nested_generator_is_prepared(self):
        for make in (
            lambda log: Div([(Probe(log) for _ in range(3))]),
            lambda log: Div(children=[(Probe(log) for _ in range(3))]),
        ):
            log: list = []
            render_nodes(make(log))
            self.assertEqual(log, ["prepare"] * 3 + ["expand"] * 3)

    def test_nested_generator_from_layout_is_prepared(self):
        log: list = []
        site = Site({
            "default_layout": NestedLayout(),
            "auto_write_exported_site_build_files": False,
        })
        site.add_page("/", NodesPage([Probe(log) for _ in range(2)]))
        site.build_site()
        self.assertEqual(log, ["prepare"] * 2 + ["expand"] * 2)

    def test_no_warning_for_supported_nesting(self):
        for name, make in self.nested_cases().items():
            with self.subTest(case=name), warnings.catch_warnings():
                warnings.simplefilter("error", UnpreparedNodesWarning)
                render_nodes(make())

    def test_generator_in_custom_container_warns(self):
        log: list = []
        container = Container([(Probe(log) for _ in range(2))])
        with self.assertWarnsRegex(
            UnpreparedNodesWarning, "inside a Container"
        ):
            html = render_nodes(Div(container))
        # the nodes are still expanded and rendered, just not prepared
        self.assertEqual(log, ["expand"] * 2)
        self.assertIn("pp", html)

    def test_callers_list_is_not_modified(self):
        generator = (Li(x) for x in ITEMS)
        children = [generator]
        Ul(children)
        self.assertIs(children[0], generator)

if __name__ == "__main__":
    unittest.main()
