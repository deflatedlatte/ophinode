import sys
import datetime
import numbers
import warnings
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, SupportsFloat, Union, cast
if sys.version_info.major == 3 and sys.version_info.minor < 9:
    from typing import Callable, Iterable, Iterator
else:
    from collections.abc import Callable, Iterable, Iterator

from ophinode.exceptions.nodes import UnpreparedNodesWarning

if TYPE_CHECKING:
    from ophinode.builder.build_context import BuildContext
    from ophinode.rendering.base import ClosedRenderable, OpenRenderable

# What layouts, elements and Expandables take and return as content: a
# str; a number, a date or a time (written as text); None or a bool (left
# out); a node; a callable that takes the BuildContext and returns
# content; or an iterable (e.g. a list or a generator) of content.
#
# This is close to what a build accepts, but not the same. A build
# accepts any numbers.Number, but type checkers do not see the types
# registered with it (such as int, float and the numbers of numpy), so
# numbers are what has __float__ (SupportsFloat) here, and complex, which
# has not. This lets through a few values that a build rejects, such as
# numpy.bool_; bytes and mappings also pass, as iterables, although a
# build rejects them too.
Content = Union[
    str,
    SupportsFloat,
    complex,
    datetime.date,
    datetime.time,
    None,
    "Expandable",
    "ClosedRenderable",
    "OpenRenderable",
    Iterable["Content"],
    Callable[["BuildContext"], "Content"],
]

# values that are written as text with str(), as children of nodes and as
# attribute values; bool (a Number) is handled separately where these are
# used, and datetime.datetime is a subclass of datetime.date
TEXT_LIKE_TYPES = (numbers.Number, datetime.date, datetime.time)

def text_of_value(value) -> str:
    """Return the text of a value of TEXT_LIKE_TYPES.

    Numbers are written with format(value), which is str(value) for
    them, except for IntEnum and IntFlag members: str() writes their
    names before Python 3.11 and their values since, but format() writes
    their values on every version. Datetimes and times with microseconds
    are written with milliseconds, because HTML allows at most three
    digits after the seconds (e.g. in datetime attributes); other dates
    and times are written with str(value).
    """
    if isinstance(value, numbers.Number):
        return format(value)
    if (
        isinstance(value, (datetime.datetime, datetime.time))
        and value.microsecond
    ):
        if isinstance(value, datetime.datetime):
            return value.isoformat(sep=" ", timespec="milliseconds")
        return value.isoformat(timespec="milliseconds")
    return str(value)

class Expandable(ABC):
    @abstractmethod
    def expand(self, context: "BuildContext") -> Content:
        pass

class Preparable(ABC):
    @abstractmethod
    def prepare(self, context: "BuildContext") -> None:
        pass


def materialize_iterators(nodes: Content) -> Content:
    """Return nodes with every one-shot iterator turned into a list.

    Generators (and other iterators) can only be iterated once, but
    nodes are walked by both the expansion preparation stage and the
    expansion stage, and a node may be shared by several pages. So
    iterators are turned into lists wherever they appear in nested
    lists and tuples, not only at the top level.

    Lists and tuples that contain no iterator are returned as is, and
    the ones that do are copied rather than changed in place, so a
    list owned by the caller is never modified. Other nodes (including
    Preparables and Expandables) are not descended into, because they
    manage their own children.
    """
    if isinstance(nodes, Iterator):
        return [materialize_iterators(node) for node in nodes]
    nodes_type = type(nodes)
    if nodes_type is not list and nodes_type is not tuple:
        return nodes
    # type checkers do not follow the checks of nodes_type
    sequence = cast("Union[list, tuple]", nodes)
    materialized = None
    for i, node in enumerate(sequence):
        new_node = materialize_iterators(node)
        if new_node is not node and materialized is None:
            materialized = list(sequence[:i])
        if materialized is not None:
            materialized.append(new_node)
    if materialized is None:
        return nodes
    return materialized if nodes_type is list else tuple(materialized)

def prepare_nodes(nodes: Content, context: "BuildContext") -> None:
    """Call prepare() on every Preparable in nodes, in document order.

    nodes can be a single node, or a list (or another iterable) of
    nodes, nested to any depth. A Preparable is not descended into,
    because its own prepare() is responsible for its children.

    Strings and callables are skipped, because callables only produce
    nodes during expansion. One-shot iterators (e.g. generators) are
    skipped too, because iterating them here would leave nothing for
    the expansion stage; materialize_iterators() turns the ones in
    lists and tuples into lists beforehand, so any iterator found here
    is reported with an UnpreparedNodesWarning.
    """
    # this runs for every node of every page, so the most common types
    # are checked first, before the slower checks against ABCs; type
    # checkers do not follow the checks of node_type, so the stack holds
    # Any to them
    stack: list = [nodes]
    pop = stack.pop
    while stack:
        node = pop()
        node_type = type(node)
        if node_type is str:
            continue
        if node_type is list or node_type is tuple:
            # push in reverse, so that nodes are prepared in order
            stack.extend(reversed(node))
        elif isinstance(node, Preparable):
            node.prepare(context)
        elif isinstance(node, Iterator):
            _warn_unprepared(node, None)
        elif (
            isinstance(node, (bytes, bytearray, memoryview))
            or isinstance(node, TEXT_LIKE_TYPES)
            or callable(node)
        ):
            # numbers before iterables: IntFlag members are iterable
            # (since Python 3.11) and yield themselves
            continue
        elif isinstance(node, Iterable):
            items = []
            for item in node:
                if isinstance(item, Iterator):
                    _warn_unprepared(item, node)
                else:
                    items.append(item)
            stack.extend(reversed(items))

def _warn_unprepared(iterator, container):
    if container is None:
        where = "a one-shot iterator"
    else:
        where = "a one-shot iterator inside a {}".format(
            container.__class__.__name__
        )
    warnings.warn(
        "{} ({}) was found while preparing nodes, so nodes in it are not "
        "prepared; use a list or a tuple instead".format(
            where, iterator.__class__.__name__
        ),
        UnpreparedNodesWarning,
        stacklevel=3,
    )
