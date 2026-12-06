"""The example programs in README.md and `python -m ophinode examples`."""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import ophinode
from ophinode.__main__ import EXAMPLES, main

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_PATH = os.path.dirname(os.path.dirname(os.path.abspath(ophinode.__file__)))

def readme_examples():
    with open(os.path.join(REPO_ROOT, "README.md"), encoding="utf-8") as f:
        blocks = re.findall(r"```python\n(.*?)```", f.read(), re.S)
    return [b for b in blocks if b.startswith("# Example program:")]

def run_cli(*arguments):
    output = io.StringIO()
    with mock.patch.object(sys, "argv", ["ophinode", "examples", *arguments]):
        with contextlib.redirect_stdout(output):
            main()
    return output.getvalue()

class ExampleSourceTest(unittest.TestCase):
    def test_readme_shows_what_the_cli_prints(self):
        self.assertEqual(
            readme_examples(),
            [run_cli(name) for name in EXAMPLES],
        )

    def test_cli_lists_every_example(self):
        self.assertEqual(
            run_cli(), "available examples: {}\n".format(", ".join(EXAMPLES))
        )

class ExampleRunTest(unittest.TestCase):
    def run_example(self, name):
        """Run an example in an empty directory, and return its output."""
        with tempfile.TemporaryDirectory() as directory:
            with open(os.path.join(directory, "example.py"), "w") as f:
                f.write(EXAMPLES[name])
            result = subprocess.run(
                [sys.executable, "example.py"],
                cwd=directory,
                env=dict(os.environ, PYTHONPATH=SRC_PATH),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=300,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            out = os.path.join(directory, "out")
            files = {}
            for root, _, names in os.walk(out):
                for file_name in names:
                    path = os.path.join(root, file_name)
                    with open(path, encoding="utf-8") as f:
                        files[os.path.relpath(path, out)] = f.read()
            return result.stdout, files

    def test_render_page(self):
        stdout, files = self.run_example("render_page")
        self.assertIn("Welcome to ophinode!", stdout)
        self.assertEqual(files, {})

    def test_basic_site(self):
        _, files = self.run_example("basic_site")
        self.assertEqual(list(files), ["index.html"])
        self.assertIn("Welcome to ophinode!", files["index.html"])

    def test_parallel_build(self):
        _, files = self.run_example("parallel_build")
        self.assertEqual(
            sorted(files),
            sorted("page{}.html".format(i) for i in range(1, 1001)),
        )
        self.assertIn("This is page1000.html.", files["page1000.html"])

    def test_sharing_data(self):
        _, files = self.run_example("sharing_data")
        self.assertEqual(
            sorted(files),
            ["index.html", os.path.join("posts", "a.html"),
             os.path.join("posts", "b.html")],
        )
        self.assertIn('<a href="/posts/a.html">A</a>', files["index.html"])
        self.assertIn('<a href="/posts/b.html">B</a>', files["index.html"])

    def test_dependency_groups(self):
        _, files = self.run_example("dependency_groups")
        self.assertEqual(sorted(files), ["a.html", "b.html", "index.html"])
        self.assertRegex(files["index.html"], r"(?s)<li>\s*A\s*</li>.*B")

if __name__ == "__main__":
    unittest.main()
