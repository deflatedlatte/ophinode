import unittest

from ophinode import Site, Page, Layout
from ophinode.builder.page_definition import PageDefinition
from ophinode.exceptions.site import NoCurrentPageError

class TextLayout(Layout):
    def build(self, page, context):
        return "x"

class RecordingPage(Page):
    """Records what page lookups return during prepare_page()."""

    def __init__(self, record):
        self.record = record

    def prepare_page(self, context):
        if context.current_page_path != "/a":
            return
        self.record["get_page()"] = context.get_page()
        self.record["get_page(path)"] = context.get_page("/b")
        self.record["get_page_definition()"] = context.get_page_definition()
        self.record["get_pages()"] = context.get_pages()
        self.record["get_page_definitions()"] = (
            context.get_page_definitions()
        )
        try:
            context.get_page("/other-group")
        except KeyError as exc:
            self.record["other group error"] = str(exc)

    def prepare_site(self, context):
        if context.current_page_path == "/a":
            self.record["root get_page()"] = context.get_page()
            self.record["root get_page_definition()"] = (
                context.get_page_definition()
            )

def make_site(record):
    pages = {path: RecordingPage(record) for path in ("/a", "/b")}
    other = RecordingPage(record)
    site = Site(
        {
            "default_layout": TextLayout(),
            "auto_write_exported_site_build_files": False,
        },
        [
            ("/a", pages["/a"]),
            ("/b", pages["/b"]),
            ("/other-group", other, "other"),
        ],
    )
    return site, pages, other

class PageAccessTest(unittest.TestCase):
    def setUp(self):
        self.record: dict = {}
        self.site, self.pages, self.other = make_site(self.record)
        self.context = self.site.build_site()

    def test_site(self):
        site = self.site
        self.assertIs(site.get_page("/a"), self.pages["/a"])
        definition = site.get_page_definition("/a")
        self.assertIsInstance(definition, PageDefinition)
        self.assertEqual(
            (definition.path, definition.page_group), ("/a", "default")
        )
        self.assertEqual(
            site.get_pages(), [self.pages["/a"], self.pages["/b"], self.other]
        )
        self.assertEqual(
            [d.path for d in site.get_page_definitions()],
            ["/a", "/b", "/other-group"],
        )

    def test_root_build_context(self):
        context = self.context
        self.assertIs(context.get_page("/other-group"), self.other)
        self.assertIs(
            context.get_page_definition("/b").page, self.pages["/b"]
        )
        self.assertCountEqual(
            context.get_pages(),
            [self.pages["/a"], self.pages["/b"], self.other],
        )
        self.assertTrue(
            all(
                isinstance(d, PageDefinition)
                for d in context.get_page_definitions()
            )
        )
        # the current page, during prepare_site()
        self.assertIs(self.record["root get_page()"], self.pages["/a"])
        self.assertEqual(
            self.record["root get_page_definition()"].path, "/a"
        )
        # after the build, there is no current page
        with self.assertRaises(NoCurrentPageError):
            context.get_page()

    def test_build_context(self):
        record = self.record
        self.assertIs(record["get_page()"], self.pages["/a"])
        self.assertIs(record["get_page(path)"], self.pages["/b"])
        self.assertEqual(record["get_page_definition()"].path, "/a")
        self.assertEqual(
            record["get_pages()"], [self.pages["/a"], self.pages["/b"]]
        )
        self.assertEqual(
            [d.path for d in record["get_page_definitions()"]], ["/a", "/b"]
        )

    def test_page_of_other_page_group_has_a_clear_error(self):
        message = self.record["other group error"]
        self.assertIn("'/other-group'", message)
        self.assertIn("page group 'default'", message)
        self.assertIn("publish()", message)

    def test_errors(self):
        for lookup in (
            self.site.get_page,
            self.site.get_page_definition,
            self.context.get_page,
            self.context.get_page_definition,
        ):
            with self.subTest(lookup=lookup):
                with self.assertRaises(KeyError):
                    lookup("/missing")
                with self.assertRaises(TypeError):
                    lookup(1)
        with self.assertRaises(TypeError):
            self.context.has_page(1)

    def test_build_context_type_checks(self):
        subcontext = self.context._subcontexts[0]
        with self.assertRaises(TypeError):
            subcontext.has_page(1)
        with self.assertRaises(TypeError):
            subcontext.get_page(1)

class Boom(Exception):
    pass

class FailingPage(Page):
    def __init__(self, failing_stage):
        self.failing_stage = failing_stage

    def fail_in(self, stage):
        if stage == self.failing_stage:
            raise Boom(stage)

    @property
    def layout(self):
        failing_page = self

        class FailingLayout(Layout):
            def build(self, page, context):
                failing_page.fail_in("build_pages")
                return "x"

        return FailingLayout()

    def prepare_site(self, context):
        self.fail_in("prepare_site")

    def prepare_page(self, context):
        self.fail_in("prepare_page_build")

    def export_page(self, context):
        self.fail_in("export_pages")
        super().export_page(context)

    def finalize_page(self, context):
        self.fail_in("finalize_page_build")

    def finalize_site(self, context):
        self.fail_in("finalize_site")

class CurrentPageAfterErrorTest(unittest.TestCase):
    def test_current_page_is_unset_when_a_stage_raises(self):
        for stage in (
            "prepare_site",
            "prepare_page_build",
            "build_pages",
            "export_pages",
            "finalize_page_build",
            "finalize_site",
        ):
            with self.subTest(stage=stage):
                site = Site(
                    {"auto_write_exported_site_build_files": False},
                    [("/page", FailingPage(stage))],
                )
                root = site.create_root_build_context()
                with self.assertRaises(Boom):
                    root.build_site()
                contexts = [root] + root._subcontexts
                for context in contexts:
                    self.assertIsNone(context.current_page_path)
                    self.assertIsNone(context.current_page)

class ExportPageWithoutCurrentPageTest(unittest.TestCase):
    def test_export_page_outside_a_page_gets_a_clear_error(self):
        # processors run outside the processing of any page
        site = Site(
            {
                "default_layout": TextLayout(),
                "auto_write_exported_site_build_files": False,
            },
            [("/page", Page())],
            [("post_render_pages", lambda context: Page().export_page(context))],
        )
        with self.assertRaisesRegex(NoCurrentPageError, "no page"):
            site.build_site()

if __name__ == "__main__":
    unittest.main()
