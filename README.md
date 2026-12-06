# ophinode
`ophinode` is a static site generator written in Python that focuses on being
a simple and flexible library for creating websites.

This project is currently in the initial development stage, and the APIs may
change at any time.

## Example programs

You can also get these example programs, and the ones in the sections below,
by running `python -m ophinode examples`.

```python
# Example program: render a page without defining a site.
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

```

```python
# Example program: create a page in a directory.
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

```

```python
# Example program: parallel build.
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

```

## Building a site

`Site.build_site()` builds each page group through these stages, in order:
`prepare_page_build`, `build_pages`, `prepare_page_expansion`, `expand_pages`,
`render_pages`, `export_pages` and `finalize_page_build`. A page group runs its
pages one at a time within a stage. You can attach processors before and after
each stage with `Site.add_processor()`, e.g. `"pre_build_pages"` or
`"post_export_pages"`.

Before any page group is built, `Page.prepare_site(context)` is called on
every page, and after every page group is built, `Page.finalize_site(context)`
is called on every page. Both run in the main process with the site-wide
`RootBuildContext`, so `prepare_site` can fill in `site_data` for all page
groups, and `finalize_site` can look at the results of the whole build.
`Page.finalize_page(context)` is called on each page during the
`finalize_page_build` stage.

### Page groups and parallel builds

Every page belongs to a page group (`"default"` unless you pass `page_group`
to `Site.add_page()`). Page groups are the unit of parallelism:

| Config key | Values | Meaning |
|---|---|---|
| `build_strategy` | `"independent"` (default), `"lockstep"` | `"independent"` builds each page group from start to finish on its own. `"lockstep"` makes every page group finish a stage before any page group starts the next one, so page groups can share data between stages. |
| `enable_parallel_build` | `False` (default), `True` | Build page groups in parallel. |
| `parallel_build_backend` | `"process"` (default), `"thread"` | Worker processes give true parallelism, but pages and processors must be picklable. Worker threads share all data, but only run in parallel on free-threaded Python builds. |
| `parallel_build_workers` | number, default `os.cpu_count()` | How many workers to use. |

With worker processes, each page group works on its own copy of `site_data`,
`page_data` and `misc_data`, so changes made by one page group are not
visible to the others during the build. Use `publish()` to share data.

### Sharing data between page groups

With the `"lockstep"` build strategy, a page group can publish values with
`context.publish(key, value)`. They become visible to every page group when
the current stage is finished, through `context.get_published(key,
page_group=...)` or `context.published_data`. With worker processes, published
values must be picklable.

```python
# Example program: share data between page groups.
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

```

### Dependency groups

Within a page group, pages are processed in the order they were added. A
dependency group lets some pages use the results of other pages in the same
stage: `Site.add_dependency("index", "posts")` processes every page in
dependency group `"posts"` before any page in `"index"`. A page's dependency
group is its path unless you pass `dependency_group` to `Site.add_page()`.

```python
# Example program: dependency groups.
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

```

- By default, a dependency applies to every stage that processes pages one at
  a time. Pass `stage` (e.g. `stage="build_pages"`) to limit it to one stage.
- Dependency groups belong to one page group (pass `page_group` to
  `add_dependency()` for groups other than `"default"`). To share data
  between page groups, use `"lockstep"` and `publish()` instead.
- A dependency cycle raises `DependencyCycleError` before any page is
  processed.

### Export paths

Export paths are normalized, so `"a.html"`, `"/a.html"` and `"//a.html"` all
refer to `/a.html`, and `..` cannot leave the export root. If two pages, page
groups or processors export a file to the same path, the build raises
`ExportPathCollisionError`. By default, files are written after the whole
site is built, so nothing is written when a collision is found.

If page groups write their own files (`auto_write_exported_page_build_files`),
the `"lockstep"` build strategy still detects collisions between page groups
before any file is written. With the `"independent"` strategy, page groups do
not wait for each other, so the collision is only found after both files were
written: the file written last is kept, and the build fails.

### Errors

The exceptions that ophinode raises, such as `ExportPathCollisionError` and
`DependencyCycleError`, can be imported from `ophinode` (or
`ophinode.exceptions`).

## Running tests

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```
