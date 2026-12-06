import argparse

EXAMPLE1 = """# Example program: render a page without defining a site.
#
# Running this program prints a HTML document to standard output.
#
from ophinode import *

class MainPage(HTML5Page):
    def body(self, context):
        return Div(
            H1("Main Page"),
            P("Welcome to ophinode!"),
        )

    def head(self, context):
        return [
            Meta(charset="utf-8"),
            Title("Main Page"),
        ]

print(render_page(MainPage(), HTML5Layout()))
"""

EXAMPLE2 = """# Example program: create a page in a directory.
#
# Running this program creates "index.html" in "./out" directory.
#
from ophinode import *

class DefaultLayout(Layout):
    def build(self, page, context):
        return [
            HTML5Doctype(),
            Html(
                Head(
                    Meta(charset="utf-8"),
                    Title(page.title()),
                    page.head(),
                ),
                Body(
                    page.body(),
                ),
            )
        ]

class MainPage(Page):
    @property
    def layout(self):
        return DefaultLayout()

    def body(self):
        return Div(
            H1("Main Page"),
            P("Welcome to ophinode!"),
        )

    def head(self):
        return []

    def title(self):
        return "Main Page"

if __name__ == "__main__":
    site = Site({
        "export_root_path"                       : "./out",
        "default_layout"                         : DefaultLayout(),
        "build_strategy"                         : "independent",
        "preserve_site_definition_across_builds" : False,
        "page_default_file_name"                 : "index.html",
        "auto_write_exported_page_build_files"   : False,
        "auto_write_exported_site_build_files"   : True,
        "return_site_data_after_page_build"      : False,
        "return_page_data_after_page_build"      : False,
        "return_misc_data_after_page_build"      : True,
        "return_built_pages_after_page_build"    : False,
        "return_expanded_pages_after_page_build" : False,
        "return_rendered_pages_after_page_build" : False,
        "return_exported_files_after_page_build" : True,
        "gather_and_merge_page_build_results"    : True,
    }, [
        ("/", MainPage()),
    ])

    site.build_site()
"""

EXAMPLE3 = """# Example program: parallel build.
#
# Running this program creates "page1.html" to "page1000.html"
# in "./out" directory.
#
import os
from ophinode import *

class DefaultLayout(Layout):
    def build(self, page, context):
        return [
            HTML5Doctype(),
            Html(
                Head(
                    Meta(charset="utf-8"),
                    Title(page.title()),
                    page.head(),
                ),
                Body(
                    page.body(),
                ),
            )
        ]

class MainPage(Page):
    def __init__(self, idx):
        self.idx = idx

    @property
    def layout(self):
        return DefaultLayout()

    def body(self):
        return Div(
            H1("Main Page"),
            P("Welcome to ophinode!"),
            P(f"This is page{self.idx}.html."),
        )

    def head(self):
        return []

    def title(self):
        return "Main Page"

if __name__ == "__main__":
    cpu_count = os.cpu_count()
    site = Site({
        "export_root_path"                       : "./out",
        "default_layout"                         : DefaultLayout(),
        "build_strategy"                         : "independent",
        "enable_parallel_build"                  : True,
        "parallel_build_workers"                 : cpu_count,
        "parallel_build_chunksize"               : 1,
        "preserve_site_definition_across_builds" : False,
        "page_default_file_name"                 : "index.html",
        "auto_write_exported_page_build_files"   : True,
        "auto_write_exported_site_build_files"   : False,
        "return_site_data_after_page_build"      : False,
        "return_page_data_after_page_build"      : False,
        "return_misc_data_after_page_build"      : True,
        "return_built_pages_after_page_build"    : False,
        "return_expanded_pages_after_page_build" : False,
        "return_rendered_pages_after_page_build" : False,
        "return_exported_files_after_page_build" : False,
        "gather_and_merge_page_build_results"    : False,
    }, [
    ])

    for i in range(1, 1001):
        page_group = i % cpu_count
        site.add_page(
            f"/page{i}.html",
            MainPage(i),
            page_group=f"{page_group}"
        )

    site.build_site()
"""

EXAMPLE4 = """# Example program: share data between page groups.
#
# Running this program creates "index.html", "posts/a.html" and
# "posts/b.html" in "./out" directory.
#
from ophinode import *

class Post(HTML5Page):
    def __init__(self, title):
        self.title = title

    def prepare_page(self, context):
        # visible to all page groups from the next stage on
        context.publish(context.current_page_path, self.title)

    def body(self, context):
        return H1(self.title)

class Index(HTML5Page):
    def body(self, context):
        posts = context.published_data.get("posts", {})
        return Ul([Li(A(title, href=path)) for path, title in posts.items()])

if __name__ == "__main__":
    site = Site({
        "export_root_path"      : "./out",
        "build_strategy"        : "lockstep",
        "enable_parallel_build" : True,
    })
    site.add_page("/posts/a.html", Post("A"), page_group="posts")
    site.add_page("/posts/b.html", Post("B"), page_group="posts")
    site.add_page("/index.html", Index(), page_group="index")
    site.build_site()
"""

EXAMPLE5 = """# Example program: dependency groups.
#
# Running this program creates "index.html", "a.html" and "b.html"
# in "./out" directory.
#
from ophinode import *

class Post(HTML5Page):
    def __init__(self, title):
        self.title = title

    def body(self, context):
        context.page_data["title"] = self.title
        return H1(self.title)

class Index(HTML5Page):
    def __init__(self, post_paths):
        self.post_paths = post_paths

    def body(self, context):
        # the posts are already built, so their page data is filled in
        return Ul([
            Li(context.get_page_data(path)["title"])
            for path in self.post_paths
        ])

if __name__ == "__main__":
    site = Site({"export_root_path": "./out"})
    site.add_page("/index.html", Index(["/a.html", "/b.html"]),
                  dependency_group="index")
    site.add_page("/a.html", Post("A"), dependency_group="posts")
    site.add_page("/b.html", Post("B"), dependency_group="posts")
    site.add_dependency("index", "posts")
    site.build_site()
"""

EXAMPLES = {
    "render_page": EXAMPLE1,
    "basic_site": EXAMPLE2,
    "parallel_build": EXAMPLE3,
    "sharing_data": EXAMPLE4,
    "dependency_groups": EXAMPLE5,
}

def main():
    parser = argparse.ArgumentParser(prog="ophinode")
    parser.add_argument("subcommand", choices=["examples"])
    parser.add_argument("arguments", nargs="*")
    args = parser.parse_args()
    if args.subcommand == "examples":
        if args.arguments and args.arguments[0] in EXAMPLES:
            print(EXAMPLES[args.arguments[0]])
        else:
            print("available examples: " + ", ".join(EXAMPLES))
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
