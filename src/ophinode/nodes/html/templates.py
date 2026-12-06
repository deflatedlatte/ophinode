from typing import TYPE_CHECKING

from ophinode.builder.page import Page
from ophinode.builder.layout import Layout
from ..base import Content, materialize_iterators
from .core import HTML5Doctype
from .elements import Html, Head, Body, Meta
from .elements.fullname import MetaElement

if TYPE_CHECKING:
    from ophinode.builder.build_context import BuildContext

class HTML5Page(Page):
    @property
    def layout(self):
        return HTML5Layout()

    def html_attributes(self, context: "BuildContext") -> dict:
        return {}

    def head(self, context: "BuildContext") -> Content:
        return []

    def body(self, context: "BuildContext") -> Content:
        return []

# what HTML5Layout calls on a page; pages that are not HTML5Pages can use
# HTML5Layout too, if they have all of them
HTML5_PAGE_METHODS = ("head", "body", "html_attributes")

class HTML5Layout(Layout[HTML5Page]):
    """A layout for HTML5Page: a doctype, then html with head and body.

    Pages are written as UTF-8, so <meta charset="utf-8"> is added at the
    start of head, unless head() already declares a character set with a
    Meta (directly, or in lists or generators). One returned by a
    callable or an Expandable cannot be seen here, so it would be
    declared twice.

    Pages that are not HTML5Pages can use it too, if they have head(),
    body() and html_attributes(); other pages raise a TypeError.
    """

    def build(self, page: HTML5Page, context: "BuildContext") -> Content:
        # type checkers cannot check that a layout given through the
        # 'default_layout' config or Page.layout suits its page, so the
        # page is checked here
        missing = [
            name for name in HTML5_PAGE_METHODS if not hasattr(page, name)
        ]
        if missing:
            raise TypeError(
                "HTML5Layout cannot build page '{}' ({}), because it has "
                "no {}".format(
                    context.current_page_path,
                    type(page).__name__,
                    ", ".join(name + "()" for name in missing),
                )
            )
        # generators become lists, so that they can be searched
        head = materialize_iterators(page.head(context))
        if not _declares_charset(head):
            head = [Meta(charset="utf-8"), head]
        return [
            HTML5Doctype(),
            Html(
                Head(head),
                Body(page.body(context)),
                # as attribute names, not keyword arguments, so that
                # they are used as they are
                attributes=page.html_attributes(context),
            )
        ]

def _declares_charset(nodes) -> bool:
    """Whether nodes contain a Meta declaring the character set."""
    stack = [nodes]
    while stack:
        node = stack.pop()
        if isinstance(node, (list, tuple)):
            stack.extend(node)
        elif isinstance(node, MetaElement):
            attributes = node.attributes
            if "charset" in attributes:
                return True
            http_equiv = attributes.get("http-equiv")
            if (
                isinstance(http_equiv, str)
                and http_equiv.lower() == "content-type"
            ):
                return True
    return False
