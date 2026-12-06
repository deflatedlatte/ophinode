import os
import pathlib
import ntpath
import posixpath
import tempfile
import unittest
from unittest import mock

from ophinode import Site, Page, Layout
from ophinode.builder.build_context import (
    normalize_export_path,
    export_target_path,
)
from ophinode.exceptions.site import (
    ExportPathCollisionError,
    InvalidExportPathError,
)

class TextLayout(Layout):
    def build(self, page, context):
        return ["hello"]

class TextPage(Page):
    pass

class ExtraFilePage(TextPage):
    def __init__(self, extra_path):
        self.extra_path = extra_path

    def export_page(self, context):
        super().export_page(context)
        context.export_file(self.extra_path, "extra")

def build(pages):
    site = Site(
        {
            "auto_write_exported_site_build_files": False,
            "default_layout": TextLayout(),
        },
        pages,
    )
    return site.build_site()

class NormalizeExportPathTest(unittest.TestCase):
    def test_normalize(self):
        cases = {
            "/a.html": "/a.html",
            "a.html": "/a.html",
            "//a.html": "/a.html",
            "///a/./b/../c.html": "/a/c.html",
            "/dir/": "/dir",
            "": "/",
            "/": "/",
            "../../etc/passwd": "/etc/passwd",    # cannot escape the root
        }
        for given, expected in cases.items():
            with self.subTest(given=given):
                self.assertEqual(normalize_export_path(given), expected)

    def test_type_error(self):
        with self.assertRaises(TypeError):
            normalize_export_path(None)

class ExportedFilesTest(unittest.TestCase):
    def test_paths_have_single_leading_slash(self):
        context = build([
            ("/index.html", TextPage()),
            ("/dir/", TextPage()),
        ])
        self.assertEqual(
            sorted(context.get_exported_file_paths()),
            ["/dir/index.html", "/index.html"],
        )
        self.assertEqual(context.get_exported_file("/index.html"), "hello")
        self.assertEqual(context.get_exported_file("index.html"), "hello")
        self.assertTrue(context.is_exported_file_path("//index.html"))

    def test_collision_between_spellings_of_same_path(self):
        with self.assertRaises(ExportPathCollisionError):
            build([("/a.html", ExtraFilePage("//a.html"))])

class MemoryviewPage(TextPage):
    def export_page(self, context):
        context.export_file("/page.bin", memoryview(b"from page"))

def export_memoryview_from_site(context):
    context.export_file("/site.bin", memoryview(b"from site"))

class MemoryviewExportTest(unittest.TestCase):
    def test_memoryview_is_written_as_bytes(self):
        for parallel in (False, True):
            with self.subTest(parallel=parallel), \
                    tempfile.TemporaryDirectory() as root:
                site = Site(
                    {
                        "export_root_path": root,
                        "default_layout": TextLayout(),
                        "enable_parallel_build": parallel,
                        "parallel_build_backend": "process",
                        "parallel_build_workers": 1,
                        "return_exported_files_after_page_build": True,
                    },
                    [("/", MemoryviewPage())],
                    [("post_prepare_site_build", export_memoryview_from_site)],
                )
                context = site.build_site()
                self.assertEqual(
                    context.get_exported_file("/page.bin"), b"from page"
                )
                for name, content in (
                    ("page.bin", b"from page"),
                    ("site.bin", b"from site"),
                ):
                    with open(os.path.join(root, name), "rb") as f:
                        self.assertEqual(f.read(), content)

def target(root, export_path, pathmod):
    return export_target_path(root, normalize_export_path(export_path), pathmod)

class ExportTargetPathTest(unittest.TestCase):
    def test_windows_paths_cannot_leave_the_root(self):
        # normalize_export_path uses POSIX rules, so backslashes and
        # drive letters reach the file system; ntpath checks them the
        # way Windows would
        root = "C:\\site\\out"
        for export_path in (
            "/C:/Windows/evil.txt",
            "/D:/evil.txt",
            "/..\\..\\evil.txt",
            "/a\\..\\..\\evil.txt",
            "/\\\\server\\share\\evil.txt",
        ):
            with self.subTest(export_path=export_path):
                with self.assertRaises(InvalidExportPathError):
                    target(root, export_path, ntpath)
        self.assertEqual(
            target(root, "/a/b.html", ntpath), "C:\\site\\out\\a\\b.html"
        )
        self.assertEqual(
            target(root, "/a\\..\\b.html", ntpath), "C:\\site\\out\\b.html"
        )

    def test_posix_paths(self):
        self.assertEqual(
            target("/srv/out", "/../../etc/passwd", posixpath),
            "/srv/out/etc/passwd",
        )
        # a backslash is an ordinary character in POSIX file names
        self.assertEqual(
            target("/srv/out", "/a\\..\\..\\x", posixpath),
            "/srv/out/a\\..\\..\\x",
        )

    def test_root_itself_is_not_a_file(self):
        with self.assertRaises(InvalidExportPathError):
            target("/srv/out", "/", posixpath)

    def test_nothing_is_written_if_a_path_is_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "out")
            site = Site(
                {
                    "export_root_path": root,
                    "default_layout": TextLayout(),
                    "page_default_file_name": None,
                },
                [("/index.html", TextPage()), ("/", TextPage())],
            )
            with self.assertRaises(InvalidExportPathError):
                site.build_site()
            self.assertFalse(os.path.exists(os.path.join(root, "index.html")))

def export_values_from_site(values):
    def processor(context):
        for path, value in values:
            context.export_file(path, value)
    return processor

class JSONExportTest(unittest.TestCase):
    def build(self, root, values):
        Site(
            {"export_root_path": root},
            [],
            [("post_prepare_site_build", export_values_from_site(values))],
        ).build_site()

    def test_other_values_are_written_as_json(self):
        with tempfile.TemporaryDirectory() as root:
            self.build(root, [("/data/index.json", {"a": [1, 2]})])
            with open(os.path.join(root, "data", "index.json")) as f:
                self.assertEqual(f.read(), '{"a": [1, 2]}')

    def test_value_that_is_not_json_leaves_no_file(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(TypeError):
                self.build(root, [("/bad/b.json", {"bad": object()})])
            # neither an empty file nor its directory is created
            self.assertFalse(os.path.exists(os.path.join(root, "bad")))

def open_with_windows_newlines(real_open):
    """Wrap pathlib.Path.open to translate newlines like Windows does.

    In text mode, newline=None writes each "\\n" as os.linesep, which is
    "\\r\\n" on Windows; this lets that be tested on any system.
    """
    def open_(self, mode="r", buffering=-1, encoding=None, errors=None,
              newline=None):
        if "b" not in mode and newline is None:
            newline = "\r\n"
        return real_open(self, mode, buffering, encoding, errors, newline)
    return open_

class TextExportTest(unittest.TestCase):
    def test_text_is_written_as_it_is_on_every_system(self):
        text = "<pre>LF\nCRLF\r\nCR\rend</pre>"
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(
                pathlib.Path,
                "open",
                open_with_windows_newlines(pathlib.Path.open),
            ):
                Site(
                    {"export_root_path": root},
                    [],
                    [(
                        "post_prepare_site_build",
                        export_values_from_site([("/page.html", text)]),
                    )],
                ).build_site()
            with open(os.path.join(root, "page.html"), "rb") as f:
                self.assertEqual(f.read(), text.encode("utf-8"))

class ExportRootTest(unittest.TestCase):
    def build(self, root):
        Site(
            {"export_root_path": root, "default_layout": TextLayout()},
            [("/a.html", TextPage())],
        ).build_site()

    def test_root_that_cannot_be_a_directory_raises_the_os_error(self):
        with tempfile.TemporaryDirectory() as base:
            open(os.path.join(base, "file"), "w").close()
            for root, errors in (
                ("file", FileExistsError),
                # FileExistsError on Windows, where the parent is created
                # (and found to be a file) first
                (
                    os.path.join("file", "out"),
                    (NotADirectoryError, FileExistsError),
                ),
            ):
                with self.subTest(root=root):
                    with self.assertRaises(errors):
                        self.build(os.path.join(base, root))

    def test_root_is_created_with_its_parents(self):
        with tempfile.TemporaryDirectory() as base:
            root = os.path.join(base, "a", "b")
            self.build(root)
            self.assertTrue(os.path.isfile(os.path.join(root, "a.html")))

class SameFileTest(unittest.TestCase):
    """Two export paths that name the same file on the file system.

    On macOS and Windows, paths that differ only in letter case do. A
    symbolic link gives the same situation on any file system.
    """

    def build(self, root, paths):
        Site(
            {"export_root_path": root, "default_layout": TextLayout()},
            [(path, TextPage()) for path in paths],
        ).build_site()

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symbolic links")
    def test_two_paths_to_the_same_file_collide(self):
        with tempfile.TemporaryDirectory() as root:
            os.mkdir(os.path.join(root, "real"))
            try:
                os.symlink(
                    os.path.join(root, "real"), os.path.join(root, "alias")
                )
            except OSError:
                self.skipTest("cannot create symbolic links")
            with self.assertRaisesRegex(
                ExportPathCollisionError,
                "'/real/page.html' and '/alias/page.html'",
            ):
                self.build(root, ["/real/page.html", "/alias/page.html"])

    def test_rebuilding_into_the_same_folder_is_not_a_collision(self):
        with tempfile.TemporaryDirectory() as root:
            paths = ["/a.html", "/b/c.html"]
            self.build(root, paths)
            self.build(root, paths)
            with open(os.path.join(root, "b", "c.html")) as f:
                self.assertEqual(f.read(), "hello")

if __name__ == "__main__":
    unittest.main()
