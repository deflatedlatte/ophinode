import sys
from typing import TypeVar, Union
if sys.version_info.major == 3 and sys.version_info.minor < 9:
    from typing import Callable, Mapping
else:
    from collections.abc import Callable, Mapping

from .builder.site import Site, ProcessorSpecs
from .builder.page import Page
from .builder.layout import Layout
from .builder.build_context import BuildContext
from .nodes.base import Content
from .nodes.html.core import HTML5Doctype
from .nodes.html.elements.fullname import HtmlElement

# the page given to render_page(), so that a default_layout that cannot
# build it (or a factory that returns such a layout) is reported by type
# checkers
_PageT = TypeVar("_PageT", bound=Page)

def render_page(
    page: _PageT,
    default_layout: Union[
        Layout[_PageT], Callable[[BuildContext], Layout[_PageT]], None
    ] = None,
    processors: ProcessorSpecs = None,
    escape_ampersands: bool = True,
    escape_tag_delimiters: bool = True,
    auto_newline: bool = True,
    auto_indent: bool = True,
    auto_indent_string: str = "  ",
) -> str:
    config = {
        "export_root_path": "/",
        "build_strategy": "independent",
        "auto_write_exported_page_build_files": False,
        "auto_write_exported_site_build_files": False,
        "return_rendered_pages_after_page_build": True,
        "html_default_escape_ampersands": escape_ampersands,
        "html_default_escape_tag_delimiters": escape_tag_delimiters,
        "disable_auto_newline_when_rendering": not auto_newline,
        "disable_auto_indent_when_rendering": not auto_indent,
        "default_auto_indent_string": auto_indent_string,
    }
    if default_layout is not None:
        config["default_layout"] = default_layout
    site = Site(config, [("/", page)], processors)
    context = site.build_site()
    result = context.get_page_build_result("default")
    return result["rendered_pages"]["/"]

# the page and layout of render_nodes(); they are defined here rather than
# in render_nodes(), because Layout[...] with a class made on each call
# would make every call slower, and typing caches such subscriptions, which
# would keep old classes alive
class _NodesPage(Page):
    def __init__(self, nodes: Content):
        self.nodes = nodes

class _NodesLayout(Layout[_NodesPage]):
    def build(self, page: _NodesPage, context: BuildContext) -> Content:
        return page.nodes

def render_nodes(
    *nodes: Content,
    processors: ProcessorSpecs = None,
    escape_ampersands: bool = True,
    escape_tag_delimiters: bool = True,
    auto_newline: bool = True,
    auto_indent: bool = True,
    auto_indent_string: str = "  ",
) -> str:
    config = {
        "export_root_path": "/",
        "build_strategy": "independent",
        "auto_write_exported_page_build_files": False,
        "auto_write_exported_site_build_files": False,
        "return_rendered_pages_after_page_build": True,
        "html_default_escape_ampersands": escape_ampersands,
        "html_default_escape_tag_delimiters": escape_tag_delimiters,
        "disable_auto_newline_when_rendering": not auto_newline,
        "disable_auto_indent_when_rendering": not auto_indent,
        "default_auto_indent_string": auto_indent_string,
    }
    config["default_layout"] = _NodesLayout()
    site = Site(config, [("/", _NodesPage(list(nodes)))], processors)
    context = site.build_site()
    result = context.get_page_build_result("default")
    return result["rendered_pages"]["/"]

def render_html(
    *nodes: Content,
    root_attributes: Union[Mapping, None] = None,
    processors: ProcessorSpecs = None,
    escape_ampersands: bool = True,
    escape_tag_delimiters: bool = True,
    auto_newline: bool = True,
    auto_indent: bool = True,
    auto_indent_string: str = "  ",
) -> str:
    root = HtmlElement(list(nodes), attributes=root_attributes)
    return render_nodes(
        [HTML5Doctype(), root],
        processors=processors,
        escape_ampersands=escape_ampersands,
        escape_tag_delimiters=escape_tag_delimiters,
        auto_newline=auto_newline,
        auto_indent=auto_indent,
        auto_indent_string=auto_indent_string,
    )
