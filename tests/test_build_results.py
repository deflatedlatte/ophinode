import time
import unittest

from ophinode import Site, Page, Layout, HTML5Layout, Div, Html, Body
from ophinode.exceptions.site import LayoutUndefinedError

class TextLayout(Layout):
    def build(self, page, context):
        return "x"

class DataWriterPage(Page):
    def prepare_page(self, context):
        context.get_page_data()["written"] = True

PATHS = ["/p0", "/p1", "/p2", "/p3"]

def build(strategy, parallel, backend):
    site = Site(
        {
            "default_layout": TextLayout(),
            "auto_write_exported_site_build_files": False,
            "build_strategy": strategy,
            "enable_parallel_build": parallel,
            "parallel_build_backend": backend,
            "return_page_data_after_page_build": True,
        },
        # one page group per page
        [(path, DataWriterPage(), "group" + path) for path in PATHS],
    )
    return site.build_site()

class PageDataMergeTest(unittest.TestCase):
    def test_page_groups_keep_each_others_page_data(self):
        # with worker processes, each page group used to return stale
        # copies of other page groups' page data, which overwrote theirs
        for strategy in ("independent", "lockstep"):
            for parallel, backend in (
                (False, "process"), (True, "thread"), (True, "process")
            ):
                with self.subTest(
                    strategy=strategy, parallel=parallel, backend=backend
                ):
                    context = build(strategy, parallel, backend)
                    for path in PATHS:
                        self.assertEqual(
                            context.get_page_data(path), {"written": True}
                        )

    def test_only_own_pages_are_returned(self):
        context = build("independent", False, "process")
        result = context.get_page_build_result("group/p0")
        self.assertEqual(list(result["page_data"]), ["/p0"])

class PlainPage(Page):
    pass

class DuckTypedHTML5Page(Page):
    def head(self, context):
        return []

    def body(self, context):
        return Div("body")

    def html_attributes(self, context):
        return {"lang": "en"}

def build_without_layout(page):
    site = Site(
        {"auto_write_exported_site_build_files": False},
        [("/page.html", page)],
    )
    return site.build_site()

class FallbackLayoutTest(unittest.TestCase):
    def test_page_without_layout_gets_a_clear_error(self):
        with self.assertRaisesRegex(
            LayoutUndefinedError, "'/page.html' \\(PlainPage\\).*default_layout"
        ):
            build_without_layout(PlainPage())

    def test_page_with_head_and_body_falls_back_to_html5_layout(self):
        context = build_without_layout(DuckTypedHTML5Page())
        html = context.get_exported_file("/page.html")
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("body", html)
        self.assertIn('<html lang="en">', html)

    def test_page_with_only_head_and_body_gets_a_clear_error(self):
        # HTML5Layout would fail on the missing html_attributes()
        class HeadAndBodyPage(Page):
            def head(self, context):
                return []

            def body(self, context):
                return []

        with self.assertRaises(LayoutUndefinedError):
            build_without_layout(HeadAndBodyPage())

def build_with_default_layout(layout, page=None):
    site = Site(
        {"default_layout": layout, "auto_write_exported_site_build_files": False},
        [("/page.html", page or PlainPage())],
    )
    return site.build_site()

class HTML5LayoutPageTest(unittest.TestCase):
    def test_page_without_html5_methods_gets_a_clear_error(self):
        with self.assertRaisesRegex(
            TypeError,
            "'/page.html' \\(PlainPage\\).*head\\(\\), body\\(\\), "
            "html_attributes\\(\\)",
        ):
            build_with_default_layout(HTML5Layout())

    def test_page_with_html5_methods_is_built(self):
        context = build_with_default_layout(
            HTML5Layout(), DuckTypedHTML5Page()
        )
        html = context.get_exported_file("/page.html")
        self.assertIn('<html lang="en">', html)

class LayoutClassTest(unittest.TestCase):
    def test_class_instead_of_instance_raises_with_a_hint(self):
        class ClassLayoutPage(Page):
            @property
            def layout(self):
                return TextLayout

        for source, build in (
            ("default_layout", lambda: build_with_default_layout(TextLayout)),
            ("layout property", lambda: build_with_default_layout(
                None, ClassLayoutPage()
            )),
        ):
            with self.subTest(source=source):
                with self.assertRaisesRegex(
                    TypeError,
                    "{}.*the class TextLayout.*did you mean "
                    "TextLayout\\(\\)\\?".format(source),
                ):
                    build()

    def test_class_with_only_optional_parameters_raises_with_a_hint(self):
        # it could be called with the context, but the context would
        # become its first argument (here, the suffix of every title)
        class SuffixLayout(Layout):
            def __init__(self, suffix=" | My Site"):
                self.suffix = suffix

            def build(self, page, context):
                return "Home{}".format(self.suffix)

        with self.assertRaisesRegex(
            TypeError, "the class SuffixLayout.*did you mean SuffixLayout\\(\\)"
        ):
            build_with_default_layout(SuffixLayout)
        context = build_with_default_layout(SuffixLayout())
        self.assertEqual(
            context.get_exported_file("/page.html"), "Home | My Site"
        )

    def test_factories_still_get_the_context(self):
        class ContextLayout(Layout):
            # a class can still be a factory, if it requires the context
            def __init__(self, context, prefix="built by "):
                self.name = prefix + context.name

            def build(self, page, context):
                return self.name

        for factory in (ContextLayout, lambda context: ContextLayout(context)):
            with self.subTest(factory=factory):
                context = build_with_default_layout(factory)
                self.assertEqual(
                    context.get_exported_file("/page.html"), "built by default"
                )

    def test_factories_see_the_page_they_make_a_layout_for(self):
        seen = {}

        class PathLayout(Layout):
            def __init__(self, path):
                self.path = path

            def build(self, page, context):
                return "layout for " + self.path

        def factory(context):
            seen[context.current_page_path] = context.current_page
            return PathLayout(context.current_page_path)

        pages = {"/a.html": PlainPage(), "/b.html": PlainPage()}
        site = Site(
            {
                "default_layout": factory,
                "auto_write_exported_site_build_files": False,
            },
            list(pages.items()),
        )
        context = site.build_site()
        self.assertEqual(seen, pages)
        for path in pages:
            self.assertEqual(
                context.get_exported_file(path), "layout for " + path
            )

class ReturnsLayout(Layout):
    def __init__(self, content):
        self.content = content

    def build(self, page, context):
        return self.content

class LayoutReturnValueTest(unittest.TestCase):
    def test_anything_an_element_accepts(self):
        # a layout returns content like any other, not only lists
        for content, expected in (
            ([Div("x"), "y"], "<div>x</div>y"),
            (Html(Body("x")), "<html><body>x</body></html>"),
            ("a<b", "a&lt;b"),
            (
                lambda context: Div(context.current_page_path),
                "<div>/page.html</div>",
            ),
            ((node for node in [Div("x")]), "<div>x</div>"),
            ([], ""),
        ):
            with self.subTest(content=content):
                context = Site(
                    {
                        "default_layout": ReturnsLayout(content),
                        "auto_write_exported_site_build_files": False,
                        "disable_auto_newline_when_rendering": True,
                    },
                    [("/page.html", PlainPage())],
                ).build_site()
                self.assertEqual(
                    context.get_exported_file("/page.html"), expected
                )

    def test_none_is_reported_as_a_missing_return(self):
        with self.assertRaisesRegex(
            TypeError,
            "ReturnsLayout.build\\(\\) returned None for page "
            "'/page.html'; did you forget to return",
        ):
            build_with_default_layout(ReturnsLayout(None))

class GroupDataCounterPage(Page):
    def prepare_page(self, context):
        data = context.page_group_data
        data["count"] = data.get("count", 0) + 1

BUILD_MODES = [
    (strategy, parallel, backend)
    for strategy in ("independent", "lockstep")
    for parallel, backend in (
        (False, "process"), (True, "thread"), (True, "process")
    )
]

def group_data_site(config):
    cfg = {
        "default_layout": TextLayout(),
        "auto_write_exported_site_build_files": False,
    }
    cfg.update(config)
    return Site(
        cfg,
        [
            ("/a", GroupDataCounterPage(), "one"),
            ("/b", GroupDataCounterPage(), "two"),
            ("/c", GroupDataCounterPage(), "two"),
        ],
        page_group_data={"one": {"count": 10}},
    )

class PageGroupDataReturnTest(unittest.TestCase):
    def test_returned_in_every_build_mode(self):
        for strategy, parallel, backend in BUILD_MODES:
            with self.subTest(
                strategy=strategy, parallel=parallel, backend=backend
            ):
                site = group_data_site({
                    "build_strategy": strategy,
                    "enable_parallel_build": parallel,
                    "parallel_build_backend": backend,
                    "return_page_group_data_after_page_build": True,
                })
                # the data given to the Site is not changed, so every
                # build starts from it again
                for _ in range(2):
                    context = site.build_site()
                    self.assertEqual(
                        context.get_page_group_data("one"), {"count": 11}
                    )
                    self.assertEqual(
                        context.get_page_group_data("two"), {"count": 2}
                    )
                    self.assertEqual(
                        context.get_page_build_result("two")[
                            "page_group_data"
                        ],
                        {"count": 2},
                    )
                    self.assertEqual(
                        site.get_page_group_data("one"), {"count": 10}
                    )

    def test_not_returned_by_default(self):
        context = group_data_site({}).build_site()
        self.assertEqual(context.get_page_group_data("one"), {"count": 10})
        self.assertEqual(context.get_page_group_data("two"), {})
        self.assertNotIn(
            "page_group_data", context.get_page_build_result("one")
        )

    def test_only_in_results_without_merging(self):
        context = group_data_site({
            "return_page_group_data_after_page_build": True,
            "gather_and_merge_page_build_results": False,
        }).build_site()
        self.assertEqual(
            context.get_page_build_result("one")["page_group_data"],
            {"count": 11},
        )
        self.assertEqual(context.get_page_group_data("one"), {"count": 10})

    def test_can_be_set_per_page_group(self):
        site = group_data_site({})
        site.get_page_group("two").set_config_value(
            "return_page_group_data_after_page_build", True
        )
        context = site.build_site()
        self.assertEqual(context.get_page_group_data("one"), {"count": 10})
        self.assertEqual(context.get_page_group_data("two"), {"count": 2})

class DataWriterGroupPage(Page):
    def prepare_page(self, context):
        context.misc_data["count"] = 1
        context.misc_data["nested"]["by_writer"] = True
        context.site_data["title"] = "changed"

class SlowReaderPage(Page):
    def prepare_page(self, context):
        # finishes after the writer, so its result is merged last
        time.sleep(0.2)

def build_writer_and_reader(strategy, parallel, backend):
    return Site(
        {
            "default_layout": TextLayout(),
            "auto_write_exported_site_build_files": False,
            "build_strategy": strategy,
            "enable_parallel_build": parallel,
            "parallel_build_backend": backend,
            # one page group per worker process
            "parallel_build_workers": 2,
            "parallel_build_chunksize": 1,
            "return_site_data_after_page_build": True,
        },
        [
            ("/w", DataWriterGroupPage(), "writer"),
            ("/r", SlowReaderPage(), "reader"),
        ],
        site_data={"title": "original"},
        misc_data={"count": 0, "untouched": 1, "nested": {}},
    ).build_site()

class ChangedDataMergeTest(unittest.TestCase):
    def test_unchanged_keys_do_not_replace_changes(self):
        # with worker processes, the reader used to return its unchanged
        # copy of every key, which replaced what the writer changed
        for strategy, parallel, backend in BUILD_MODES:
            with self.subTest(
                strategy=strategy, parallel=parallel, backend=backend
            ):
                context = build_writer_and_reader(strategy, parallel, backend)
                self.assertEqual(
                    context.get_misc_data(),
                    {"count": 1, "untouched": 1, "nested": {"by_writer": True}},
                )
                self.assertEqual(context.get_site_data(), {"title": "changed"})

    def test_worker_processes_return_only_changed_keys(self):
        for strategy in ("independent", "lockstep"):
            with self.subTest(strategy=strategy):
                context = build_writer_and_reader(strategy, True, "process")
                writer = context.get_page_build_result("writer")
                reader = context.get_page_build_result("reader")
                # a change inside a nested object counts as a change
                self.assertEqual(
                    writer["misc_data"],
                    {"count": 1, "nested": {"by_writer": True}},
                )
                self.assertEqual(writer["site_data"], {"title": "changed"})
                self.assertEqual(reader["misc_data"], {})
                self.assertEqual(reader["site_data"], {})

class PathLayout(Layout):
    def build(self, page, context):
        return context.current_page_path

class ChunkedProcessBuildTest(unittest.TestCase):
    def test_every_page_group_is_built_once(self):
        # with the "independent" strategy and worker processes, page
        # groups are given to workers in chunks, and a worker that
        # finishes a chunk is given the next one
        for groups, chunksize, workers in (
            (7, 3, 2),    # more chunks than workers, last one shorter
            (5, 1, 1),    # one worker builds every chunk
            (1, 1, 8),    # fewer page groups than workers
            (4, 10, 3),   # a single chunk
        ):
            with self.subTest(
                groups=groups, chunksize=chunksize, workers=workers
            ):
                paths = ["/p{}".format(i) for i in range(groups)]
                site = Site(
                    {
                        "default_layout": PathLayout(),
                        "auto_write_exported_site_build_files": False,
                        "enable_parallel_build": True,
                        "parallel_build_backend": "process",
                        "parallel_build_chunksize": chunksize,
                        "parallel_build_workers": workers,
                    },
                    [(path, Page(), "group" + path) for path in paths],
                )
                context = site.build_site()
                self.assertEqual(
                    context.get_exported_files(),
                    {path: path for path in paths},
                )
                for path in paths:
                    self.assertEqual(
                        context.get_page_build_result("group" + path)["name"],
                        "group" + path,
                    )

if __name__ == "__main__":
    unittest.main()
