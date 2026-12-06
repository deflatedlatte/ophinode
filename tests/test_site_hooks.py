import unittest

from ophinode import Site, Page, Layout
from ophinode.builder.build_phase import BuildPhase
from ophinode.builder.root_build_context import RootBuildContext

class TextLayout(Layout):
    def build(self, page, context):
        # prepare_site runs before any page is built
        return [context.site_data["prepared"][context.current_page_path]]

class HookPage(Page):
    @property
    def layout(self):
        return TextLayout()

    def prepare_site(self, context):
        assert isinstance(context, RootBuildContext)
        assert context.get_build_phase() == BuildPhase.PREPARE_SITE_BUILD
        assert context.current_page is self
        path = context.current_page_path
        assert path is not None
        context.site_data.setdefault("prepared", {})[path] = "page " + path
        context.misc_data.setdefault("events", []).append(("prepare", path))

    def finalize_site(self, context):
        assert isinstance(context, RootBuildContext)
        assert context.get_build_phase() == BuildPhase.FINALIZE_SITE_BUILD
        assert context.current_page is self
        path = context.current_page_path
        # every page group is built before finalize_site runs
        context.misc_data["exported_at_finalize"] = sorted(
            context.get_exported_file_paths()
        )
        context.misc_data.setdefault("events", []).append(("finalize", path))

MODES = [
    (strategy, parallel, backend)
    for strategy in ("independent", "lockstep")
    for parallel, backend in ((False, "process"), (True, "thread"),
                              (True, "process"))
]

def make_site(strategy, parallel, backend):
    site = Site({
        "auto_write_exported_site_build_files": False,
        "build_strategy": strategy,
        "enable_parallel_build": parallel,
        "parallel_build_backend": backend,
        "parallel_build_workers": 2,
        "return_exported_files_after_page_build": True,
    })
    site.add_page("/a.html", HookPage(), "one")
    site.add_page("/b.html", HookPage(), "two")
    site.add_page("/c.html", HookPage(), "one")
    return site

class SiteHooksTest(unittest.TestCase):
    def test_prepare_and_finalize_site_in_every_build_mode(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                context = make_site(*mode).build_site()
                self.assertEqual(
                    context.get_exported_file("/b.html"), "page /b.html"
                )
                events = context.misc_data["events"]
                self.assertEqual(
                    [p for e, p in events if e == "prepare"],
                    ["/a.html", "/c.html", "/b.html"],
                )
                self.assertEqual(
                    [p for e, p in events if e == "finalize"],
                    ["/a.html", "/c.html", "/b.html"],
                )
                self.assertEqual(
                    context.misc_data["exported_at_finalize"],
                    ["/a.html", "/b.html", "/c.html"],
                )
                self.assertIsNone(context.current_page)
                self.assertIsNone(context.current_page_path)

class SpecificationErrorTest(unittest.TestCase):
    def test_processor_spec_with_wrong_length(self):
        for spec in (("pre_build_pages",), ("pre_build_pages", print, None, 1)):
            with self.subTest(length=len(spec)):
                with self.assertRaisesRegex(
                    ValueError,
                    r"expected 2~3, but {} given".format(len(spec)),
                ):
                    Site(processors=[spec])

if __name__ == "__main__":
    unittest.main()
