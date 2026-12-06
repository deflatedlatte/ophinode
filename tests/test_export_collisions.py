import os
import tempfile
import unittest

from ophinode import Site, Page, Layout
from ophinode.exceptions.site import ExportPathCollisionError

BUILD_MODES = [
    (strategy, parallel, backend)
    for strategy in ("independent", "lockstep")
    for parallel, backend in (
        (False, "process"), (True, "process"), (True, "thread")
    )
]

class TextLayout(Layout):
    def build(self, page, context):
        return [context.current_page_path]

class TextPage(Page):
    pass

def export_index_from_site(context):
    context.export_file("/a/index.html", "from the site build")

def export_late_file(context):
    context.export_file("/late.html", "from " + context.name)

def make_site(config):
    cfg = {
        "default_layout": TextLayout(),
        "auto_write_exported_site_build_files": False,
        "parallel_build_workers": 2,
    }
    cfg.update(config)
    return Site(cfg)

def add_colliding_pages(site):
    # different page paths, but both are exported to "/a/index.html"
    site.add_page("/a/", TextPage(), "one")
    site.add_page("/a/index.html", TextPage(), "two")
    site.add_page("/b.html", TextPage(), "two")

def mode_config(strategy, parallel, backend):
    return {
        "build_strategy": strategy,
        "enable_parallel_build": parallel,
        "parallel_build_backend": backend,
    }

class ExportPathCollisionTest(unittest.TestCase):
    def assert_collision(self, site, *names):
        with self.assertRaises(ExportPathCollisionError) as cm:
            site.build_site()
        message = str(cm.exception)
        self.assertIn("'/a/index.html'", message)
        for name in names:
            self.assertIn(name, message)

    def test_collision_between_page_groups_in_every_mode(self):
        for mode in BUILD_MODES:
            with self.subTest(mode=mode):
                site = make_site(mode_config(*mode))
                add_colliding_pages(site)
                self.assert_collision(site, "'one'", "'two'")

    def test_detected_without_returning_or_merging_files(self):
        for mode in BUILD_MODES:
            with self.subTest(mode=mode):
                config = mode_config(*mode)
                config.update({
                    "return_exported_files_after_page_build": False,
                    "gather_and_merge_page_build_results": False,
                })
                site = make_site(config)
                add_colliding_pages(site)
                self.assert_collision(site, "'one'", "'two'")

    def test_lockstep_fails_before_page_groups_write_files(self):
        for mode in BUILD_MODES:
            if mode[0] != "lockstep":
                continue
            with self.subTest(mode=mode), \
                    tempfile.TemporaryDirectory() as root:
                config = mode_config(*mode)
                config.update({
                    "export_root_path": root,
                    "auto_write_exported_page_build_files": True,
                })
                site = make_site(config)
                add_colliding_pages(site)
                self.assert_collision(site)
                written = [
                    os.path.join(d, f)
                    for d, _, files in os.walk(root) for f in files
                ]
                self.assertEqual(written, [])

    def test_lockstep_checks_files_exported_after_export_pages(self):
        # these used to be checked only when page build results arrived,
        # after page groups had written (and overwritten) their files
        for mode in BUILD_MODES:
            if mode[0] != "lockstep":
                continue
            with self.subTest(mode=mode), \
                    tempfile.TemporaryDirectory() as root:
                config = mode_config(*mode)
                config.update({
                    "export_root_path": root,
                    "auto_write_exported_page_build_files": True,
                })
                site = make_site(config)
                site.add_page("/x.html", TextPage(), "one")
                site.add_page("/y.html", TextPage(), "two")
                for group in ("one", "two"):
                    site.add_processor(
                        "post_finalize_page_build", export_late_file, group
                    )
                with self.assertRaisesRegex(
                    ExportPathCollisionError,
                    "'one' and page group 'two' both exported '/late.html'",
                ):
                    site.build_site()
                written = [
                    os.path.join(d, f)
                    for d, _, files in os.walk(root) for f in files
                ]
                self.assertEqual(written, [])

    def test_collision_with_file_exported_before_page_build(self):
        site = make_site({})
        site.add_processor("pre_prepare_site_build", export_index_from_site)
        site.add_page("/a/", TextPage(), "one")
        self.assert_collision(site, "the site build", "'one'")

    def test_collision_with_file_exported_after_page_build(self):
        site = make_site({
            "return_exported_files_after_page_build": False,
            "gather_and_merge_page_build_results": False,
        })
        site.add_processor("post_finalize_site_build", export_index_from_site)
        site.add_page("/a/", TextPage(), "one")
        # the site build is the caller, so only the page group is named
        self.assert_collision(site, "'one'")

    def test_no_collision(self):
        for mode in BUILD_MODES:
            with self.subTest(mode=mode):
                site = make_site(mode_config(*mode))
                site.add_page("/a/", TextPage(), "one")
                site.add_page("/b.html", TextPage(), "two")
                context = site.build_site()
                self.assertEqual(
                    sorted(context.get_exported_file_paths()),
                    ["/a/index.html", "/b.html"],
                )
                self.assertEqual(
                    context.get_page_build_result("one")["exported_paths"],
                    ["/a/index.html"],
                )

if __name__ == "__main__":
    unittest.main()
