import unittest

from ophinode import Site, Page, Layout
from ophinode.builder.dependency import DependencyManager
from ophinode.exceptions.site import (
    DependencyCycleError,
    UnknownDependencyGroupError,
)

# (stage, path) entries appended by pages, for builds in this process
EVENTS: list = []

class RecordingLayout(Layout):
    def build(self, page, context):
        EVENTS.append(("build_pages", context.current_page_path))
        return page.content(context)

class RecordingPage(Page):
    def __init__(self, title):
        self.title = title

    @property
    def layout(self):
        return RecordingLayout()

    def prepare_site(self, context):
        EVENTS.append(("prepare_site", context.current_page_path))

    def prepare_page(self, context):
        EVENTS.append(("prepare_page_build", context.current_page_path))

    def finalize_page(self, context):
        EVENTS.append(("finalize_page_build", context.current_page_path))

    def content(self, context):
        # posts leave their title in page_data while being built, so the
        # index can only see them if posts are built first
        context.page_data["title"] = self.title
        return [self.title]

class IndexPage(RecordingPage):
    def __init__(self, post_paths):
        super().__init__("Index")
        self.post_paths = post_paths

    def content(self, context):
        titles = [
            context.get_page_data(p).get("title", "MISSING")
            for p in self.post_paths
        ]
        return ["Index: " + ", ".join(titles)]

def events_of(stage):
    return [path for s, path in EVENTS if s == stage]

def make_site(config=None):
    cfg = {"auto_write_exported_site_build_files": False}
    cfg.update(config or {})
    return Site(cfg)

class DependencyManagerTest(unittest.TestCase):
    def test_order_follows_dependencies_and_insertion(self):
        dm = DependencyManager()
        for name in ("a", "b", "c", "d"):
            dm.add_node(name, name)
        dm.add_dependency("a", "c")
        dm.add_dependency("c", "d")
        self.assertEqual(dm.resolve_order(), ["b", "d", "c", "a"])

    def test_node_with_several_values(self):
        dm = DependencyManager()
        dm.add_node("index", "/")
        dm.add_node("posts", "/p1")
        dm.add_node("posts", "/p2")
        dm.add_dependency("index", "posts")
        self.assertEqual(dm.resolve_order(), ["/p1", "/p2", "/"])

    def test_duplicate_dependency(self):
        dm = DependencyManager()
        dm.add_node("a", 1)
        dm.add_node("b", 2)
        dm.add_dependency("a", "b")
        dm.add_dependency("a", "b")
        self.assertEqual(dm.resolve_order(), [2, 1])

    def test_dependency_on_fulfilled_node(self):
        dm = DependencyManager()
        dm.add_node("a", 1)
        dm.add_node("b", 2)
        dm.fulfill_node("b")
        dm.add_dependency("a", "b")
        self.assertIn("a", dm.ready_nodes)

    def test_cycle(self):
        dm = DependencyManager()
        for name in ("a", "b", "c", "x"):
            dm.add_node(name, name)
        dm.add_dependency("x", "a")    # x is blocked by the cycle
        dm.add_dependency("a", "b")
        dm.add_dependency("b", "c")
        dm.add_dependency("c", "a")
        with self.assertRaises(DependencyCycleError) as cm:
            dm.resolve_order()
        message = str(cm.exception)
        for name in ("'a'", "'b'", "'c'"):
            self.assertIn(name, message)
        self.assertNotIn("'x'", message)

    def test_unknown_node(self):
        dm = DependencyManager()
        dm.add_node("a", 1)
        with self.assertRaises(UnknownDependencyGroupError):
            dm.add_dependency("a", "nope")

    def test_fulfill_node_that_is_not_ready(self):
        dm = DependencyManager()
        dm.add_node("a", 1)
        dm.add_node("b", 2)
        dm.add_dependency("a", "b")
        with self.assertRaises(ValueError):
            dm.fulfill_node("a")

class DependencyGroupBuildTest(unittest.TestCase):
    def setUp(self):
        EVENTS.clear()

    def blog_site(self, config=None, stage=None):
        site = make_site(config)
        posts = ["/posts/a.html", "/posts/b.html"]
        # the index is added first, so without dependencies it is built
        # before the posts and cannot see their titles
        site.add_page("/index.html", IndexPage(posts), "blog", "index")
        site.add_page(posts[0], RecordingPage("A"), "blog", "posts")
        site.add_page(posts[1], RecordingPage("B"), "blog", "posts")
        return site

    def index_html(self, context):
        return context.get_exported_file("/index.html")

    def test_without_dependencies_order_is_insertion_order(self):
        site = self.blog_site()
        context = site.build_site()
        self.assertEqual(
            events_of("build_pages"),
            ["/index.html", "/posts/a.html", "/posts/b.html"],
        )
        self.assertIn("MISSING", self.index_html(context))

    def test_dependency_orders_every_stage(self):
        site = self.blog_site()
        site.add_dependency("index", "posts", page_group="blog")
        context = site.build_site()
        expected = ["/posts/a.html", "/posts/b.html", "/index.html"]
        self.assertEqual(events_of("prepare_page_build"), expected)
        self.assertEqual(events_of("build_pages"), expected)
        self.assertEqual(events_of("finalize_page_build"), expected)
        self.assertIn("Index: A, B", self.index_html(context))

    def test_finalize_page_is_called_for_every_page(self):
        site = self.blog_site()
        site.build_site()
        self.assertEqual(
            events_of("finalize_page_build"),
            ["/index.html", "/posts/a.html", "/posts/b.html"],
        )

    def test_dependency_for_finalize_stage_only(self):
        site = self.blog_site()
        site.add_dependency(
            "index", "posts", page_group="blog", stage="finalize_page_build"
        )
        site.build_site()
        self.assertEqual(
            events_of("build_pages"),
            ["/index.html", "/posts/a.html", "/posts/b.html"],
        )
        self.assertEqual(
            events_of("finalize_page_build"),
            ["/posts/a.html", "/posts/b.html", "/index.html"],
        )

    def test_dependency_for_one_stage(self):
        site = self.blog_site()
        site.add_dependency(
            "index", "posts", page_group="blog", stage="build_pages"
        )
        context = site.build_site()
        self.assertEqual(
            events_of("prepare_page_build"),
            ["/index.html", "/posts/a.html", "/posts/b.html"],
        )
        self.assertEqual(
            events_of("build_pages"),
            ["/posts/a.html", "/posts/b.html", "/index.html"],
        )
        self.assertIn("Index: A, B", self.index_html(context))

    def test_page_path_is_default_dependency_group(self):
        site = make_site()
        site.add_page("/b.html", RecordingPage("B"))
        site.add_page("/a.html", RecordingPage("A"))
        site.add_dependency("/b.html", "/a.html")
        site.build_site()
        self.assertEqual(events_of("build_pages"), ["/a.html", "/b.html"])

    def test_cycle_fails_before_any_page_runs(self):
        # before prepare_site() and site build processors, too
        processors_run = []
        site = make_site()
        site.add_processor(
            "pre_prepare_site_build", lambda context: processors_run.append(1)
        )
        site.add_page("/a.html", RecordingPage("A"))
        site.add_page("/b.html", RecordingPage("B"))
        site.add_dependency("/a.html", "/b.html")
        site.add_dependency("/b.html", "/a.html", stage="build_pages")
        with self.assertRaises(DependencyCycleError):
            site.build_site()
        self.assertEqual(EVENTS, [])
        self.assertEqual(processors_run, [])

    def test_unknown_dependency_group(self):
        site = make_site()
        site.add_page("/a.html", RecordingPage("A"))
        site.add_dependency("/a.html", "/missing.html")
        with self.assertRaises(UnknownDependencyGroupError):
            site.build_site()
        self.assertEqual(EVENTS, [])

    def test_dependency_groups_cannot_span_page_groups(self):
        site = make_site()
        site.add_page("/a.html", RecordingPage("A"), "one")
        site.add_page("/b.html", RecordingPage("B"), "two")
        site.add_dependency("/a.html", "/b.html", page_group="one")
        with self.assertRaises(UnknownDependencyGroupError) as cm:
            site.build_site()
        self.assertIn("publish()", str(cm.exception))

    def test_invalid_arguments(self):
        site = make_site()
        with self.assertRaises(ValueError):
            site.add_dependency("a", "a")
        with self.assertRaises(ValueError):
            site.add_dependency("a", "b", stage="no_such_stage")
        with self.assertRaises(TypeError):
            site.add_page("/x.html", RecordingPage("X"), None, 42)

    def test_same_result_in_every_build_mode(self):
        modes = [
            (strategy, parallel, backend)
            for strategy in ("independent", "lockstep")
            for parallel, backend in (
                (False, "process"), (True, "process"), (True, "thread")
            )
        ]
        for strategy, parallel, backend in modes:
            with self.subTest(
                strategy=strategy, parallel=parallel, backend=backend
            ):
                site = self.blog_site({
                    "build_strategy": strategy,
                    "enable_parallel_build": parallel,
                    "parallel_build_backend": backend,
                    "parallel_build_workers": 2,
                })
                # a second page group, so parallel builds have something
                # to run side by side
                site.add_page("/other.html", RecordingPage("O"), "other")
                site.add_dependency("index", "posts", page_group="blog")
                context = site.build_site()
                self.assertIn("Index: A, B", self.index_html(context))

    def test_preserve_site_definition_keeps_dependencies(self):
        site = self.blog_site({"preserve_site_definition_across_builds": True})
        site.add_dependency("index", "posts", page_group="blog")
        for _ in range(2):
            context = site.build_site()
            self.assertIn("Index: A, B", self.index_html(context))

if __name__ == "__main__":
    unittest.main()
