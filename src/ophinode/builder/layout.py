from typing import TYPE_CHECKING, Generic, TypeVar
from abc import ABC, abstractmethod

from .page import Page
from ophinode.nodes.base import Content

if TYPE_CHECKING:
    from .build_context import BuildContext

# The kind of page a layout builds, as in Layout[HTML5Page]. It is
# contravariant, because a layout that builds any Page can also build an
# HTML5Page. Only type checkers use it: nothing checks it at runtime.
PageT = TypeVar("PageT", bound=Page, contravariant=True)

class Layout(ABC, Generic[PageT]):
    @abstractmethod
    def build(self, page: PageT, context: "BuildContext") -> Content:
        """Return the content of page.

        The content can be anything an element accepts as its children:
        a single node (e.g. an Html element), a str, a callable, or a
        list of them. Return [] for an empty page; None is an error,
        because it usually means a missing return statement.
        """
        pass

