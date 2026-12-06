import sys
if sys.version_info.major == 3 and sys.version_info.minor < 9:
    from typing import Callable, Mapping, Iterable, Sequence
else:
    from collections.abc import Callable, Mapping, Iterable, Sequence
import json
import inspect
import pickle
from multiprocessing.reduction import ForkingPickler
import types
import os.path
import posixpath
import pathlib
import collections
import contextlib
import traceback
from typing import Any, Generic, Union, cast

from .page import Page
from .page_definition import PageDefinition
from .layout import Layout
from .build_phase import BuildPhase
from .dependency import DependencyManager
from .config import (
    BUILD_CONTEXT_CONFIG_KEYS,
    DefaultConfig,
)
from ophinode.exceptions.site import (
    LayoutUndefinedError,
    InvalidExportPathError,
    RootPathUndefinedError,
    NoCurrentPageError,
    ExportPathCollisionError,
    UnknownDependencyGroupError,
    WorkerExceptionError,
)
from ophinode.nodes.base import (
    Expandable,
    prepare_nodes,
    materialize_iterators,
    TEXT_LIKE_TYPES,
    text_of_value,
)
from ophinode.nodes.html import TextNode, HTML5Layout
from ophinode.nodes.html.templates import HTML5_PAGE_METHODS
from ophinode.nodes.html.core import MAPPING_CONTENT_HINT
from ophinode.nodes.html.core import (
    escape_settings_of,
    text_node_with_escaping,
)
from ophinode.rendering.base import ClosedRenderable, OpenRenderable
from ophinode.rendering.render_node import RenderNode
from ophinode.exceptions.rendering import NonRenderableNodeError

class _StackDelimiter:
    """Marks where the content of an expanded node ends on the stack.

    It keeps the escape settings that were in effect before the node, so
    that they are restored when its content ends.
    """
    __slots__ = ("saved_escaping",)

    def __init__(self, saved_escaping):
        self.saved_escaping = saved_escaping

def _as_sequence(nodes: Iterable) -> Sequence:
    """Return nodes as a sequence, so that it can be reversed.

    Generators and other iterables that are not sequences (e.g. map
    objects or sets) are turned into lists.
    """
    if isinstance(nodes, Sequence):
        return nodes
    return list(nodes)

_NO_DEFAULT = object()

PAGE_BUILD_STAGES = (
    "prepare_page_build",
    "build_pages",
    "prepare_page_expansion",
    "expand_pages",
    "render_pages",
    "export_pages",
    "finalize_page_build",
)

def processor_stages_of(stages) -> tuple:
    """Names of the pre- and post-processor stages around stages."""
    return tuple(
        prefix + stage for stage in stages for prefix in ("pre_", "post_")
    )

# e.g. "pre_build_pages", "post_build_pages", ...
PAGE_BUILD_PROCESSOR_STAGES = processor_stages_of(PAGE_BUILD_STAGES)

def collect_processors(processors: Mapping, stages) -> dict:
    """Return processors as {stage: [processor, ...]} for every stage.

    Stages without processors get an empty list, so the result can be
    indexed by any stage in stages.
    """
    collected: dict = {stage: [] for stage in stages}
    for stage, stage_processors in processors.items():
        if stage not in collected:
            raise ValueError("invalid processor stage: '{}'".format(stage))
        for processor in stage_processors:
            if not callable(processor):
                raise ValueError("pre- and post-processors must be callable")
            collected[stage].append(processor)
    return collected

# stages after which lockstep builds check exported paths for collisions
# between page groups, before any page group writes its files: after
# "export_pages" to stop early, and after the last stage for files
# exported later (e.g. by finalize_page() or post-processors)
EXPORT_PATH_CHECK_STAGES = ("export_pages", "finalize_page_build")

# stages that process pages one by one, so dependency groups can order them
DEPENDENCY_STAGES = (
    "prepare_page_build",
    "build_pages",
    "prepare_page_expansion",
    "expand_pages",
    "render_pages",
    "export_pages",
    "finalize_page_build",
)

def resolve_page_order(
    page_group_name: str, pages: list, dependencies: dict
) -> dict:
    """Order the pages of each stage that has dependencies.

    Return a dict of stage -> pages in the order they are processed in
    that stage. Raises ValueError for an unknown stage, and
    UnknownDependencyGroupError or DependencyCycleError for bad
    dependencies.
    """
    page_order: dict = {}
    if not dependencies:
        return page_order
    known_groups = {page_def.dependency_group for page_def in pages}
    for stage, edges in dependencies.items():
        if stage not in DEPENDENCY_STAGES:
            raise ValueError(
                "invalid stage for a dependency: '{}'".format(stage)
            )
        if not edges:
            continue
        for source, target in edges:
            for name in (source, target):
                if name not in known_groups:
                    raise UnknownDependencyGroupError(
                        "page group '{}' has no page in dependency "
                        "group '{}' (dependency groups cannot span "
                        "page groups; use the \"lockstep\" build "
                        "strategy and publish() to share data between "
                        "page groups)".format(page_group_name, name)
                    )
        manager = DependencyManager()
        for page_def in pages:
            manager.add_node(page_def.dependency_group, page_def)
        for source, target in edges:
            manager.add_dependency(source, target)
        page_order[stage] = manager.resolve_order()
    return page_order

def normalize_export_path(export_path: str) -> str:
    """Normalize an export path to the form "/a/b.html".

    posixpath is used because export paths are URL-like, and a leading
    "//" is collapsed (normpath keeps exactly two leading slashes).
    """
    if not isinstance(export_path, str):
        raise TypeError(
            "export path must be a str, not {}".format(
                export_path.__class__.__name__
            )
        )
    return "/" + posixpath.normpath("/" + export_path).lstrip("/")

def _constructor_signature(cls) -> inspect.Signature:
    """Return the signature of calling cls.

    Before Python 3.9, typing.Generic has a __new__(cls, *args, **kwds)
    of its own, which inspect.signature() reports for every class that
    derives from a generic class (such as Layout), instead of the
    signature of its __init__. So the signature of __init__ is used for
    those, without its first parameter (self).
    """
    if sys.version_info < (3, 9) and cls.__new__ is Generic.__new__:
        signature = inspect.signature(cls.__init__)
        parameters = list(signature.parameters.values())[1:]
        return signature.replace(parameters=parameters)
    return inspect.signature(cls)

def _is_layout_factory_class(cls) -> bool:
    """Whether a Layout class is a factory to call with the context.

    It is if its constructor requires an argument and can take one (True
    if that cannot be told). A class whose parameters are all optional
    was most likely given without () by mistake, and calling it with the
    context would silently pass the context as its first argument.
    """
    try:
        signature = _constructor_signature(cls)
    except ValueError:
        # no signature available (e.g. some built-in types)
        return True
    try:
        signature.bind(None)
    except TypeError:
        return False
    try:
        signature.bind()
    except TypeError:
        return True
    return False

def _own_export_data(data):
    """Copy a memoryview into bytes before it is stored for export.

    A memoryview cannot be pickled (to send it from a worker process)
    or written as is, and it may change if its underlying buffer does.
    """
    if isinstance(data, memoryview):
        return data.tobytes()
    return data

def write_files_to_directory(exported_files: Mapping, export_root_path):
    """Write exported files ({export path: content}) under export_root_path.

    bytes and bytearray are written as is, str is written as UTF-8, and
    any other value is written as JSON.
    """
    if (
        not isinstance(export_root_path, str)
        and export_root_path is not None
    ):
        raise TypeError("export_root_path must be a str or None")

    if not export_root_path:
        raise RootPathUndefinedError(
            "failed to write exported files because export_root_path is "
            "not set"
        )

    # check every path first, so that nothing is written if one is bad
    targets = [
        (path, export_target_path(export_root_path, path), file_content)
        for path, file_content in exported_files.items()
    ]

    # Two export paths can name the same file on some file systems (e.g.
    # paths that differ only in letter case on macOS and Windows), and
    # writing both would silently keep only one of them. Like
    # os.path.samefile(), files are identified by their device and inode
    # numbers, kept for every file written in this call so that each
    # path is checked once.
    written: dict = {}    # (st_dev, st_ino) -> export path
    pathlib.Path(export_root_path).mkdir(parents=True, exist_ok=True)
    for path, target, file_content in targets:
        if os.path.exists(target):
            other_path = written.get(_file_identity(os.stat(target)))
            if other_path is not None:
                raise ExportPathCollisionError(
                    "'{}' and '{}' would be written to the same file on "
                    "this file system (do they differ only in letter case "
                    "or in Unicode normalization?)".format(other_path, path)
                )
        if not isinstance(file_content, (bytes, bytearray, str)):
            # converted before the file is opened, so a value that cannot
            # be converted does not leave an empty or truncated file;
            # only one file's JSON is held in memory at a time
            file_content = json.dumps(file_content)
        target_path = pathlib.Path(target)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(file_content, str):
            # newline="" writes the text as it is; otherwise each "\n"
            # becomes "\r\n" on Windows (and "\r\n" becomes "\r\r\n")
            with target_path.open(
                mode="w", encoding="utf-8", newline=""
            ) as f:
                f.write(file_content)
        else:
            with target_path.open(mode="wb") as f:
                f.write(file_content)
        identity = _file_identity(os.stat(target))
        if identity is not None:
            written[identity] = path

def _file_identity(stat_result):
    """Return what identifies a file, or None if it cannot be told.

    Some file systems report 0 as the inode number of every file, so
    files cannot be told apart there, and they are not checked.
    """
    if not stat_result.st_ino:
        return None
    return (stat_result.st_dev, stat_result.st_ino)

def export_target_path(
    export_root_path: str, export_path: str, pathmod=os.path
) -> str:
    """Return where the file of export_path is written under the root.

    Export paths are normalized with POSIX rules, which do not treat a
    backslash or a drive letter specially. On Windows, those can still
    point outside export_root_path (e.g. "/C:/x" or "/..\\x"), so the
    resulting path is checked with the rules of the operating system
    (pathmod, which is only replaced for testing).

    Raises InvalidExportPathError if the file would not be inside
    export_root_path.
    """
    root = pathmod.abspath(export_root_path)
    target = pathmod.abspath(pathmod.join(root, export_path.lstrip("/")))
    try:
        inside = (
            pathmod.commonpath([root, target]) == root and target != root
        )
    except ValueError:
        # e.g. paths on different drives on Windows
        inside = False
    if not inside:
        raise InvalidExportPathError(
            "export path {!r} would be written to {!r}, which is not "
            "inside the export root {!r}".format(export_path, target, root)
        )
    return target

def apply_published_changes(published_data: dict, changes_by_page_group):
    """Apply {page group: (updated values, deleted keys)} in place."""
    for page_group, (updates, deletions) in changes_by_page_group.items():
        namespace = published_data.setdefault(page_group, {})
        namespace.update(updates)
        for key in deletions:
            namespace.pop(key, None)

def _read_only_published_view(published_data: dict) -> Mapping:
    return types.MappingProxyType({
        page_group: types.MappingProxyType(namespace)
        for page_group, namespace in published_data.items()
    })

# how _expand_page() handles a node, decided by _node_kind()
_DELIMITER = "delimiter"
_TEXT = "text"
_CLASS = "class"
_CALLABLE = "callable"
_ITERABLE = "iterable"
_ELEMENT = "element"
_EXPANDABLE = "expandable"
_TEXT_NODE = "text node"
_RENDERABLE = "renderable"
_NOTHING = "nothing"
_TEXT_LIKE = "text-like"
_MAPPING = "mapping"
_NON_RENDERABLE = "non-renderable"

def _node_kind(node) -> str:
    """Decide how _expand_page() handles node.

    The result depends only on the type of node, so it can be cached by
    type. The order of the checks matters: classes are callable, bytes
    are iterable (but their items are not nodes), bool is a Number, and
    IntFlag members are both numbers and iterables.
    """
    if isinstance(node, _StackDelimiter):
        return _DELIMITER
    if isinstance(node, str):
        return _TEXT
    if isinstance(node, type):
        return _CLASS
    if callable(node):
        return _CALLABLE
    if isinstance(node, (bytes, bytearray, memoryview)):
        return _NON_RENDERABLE
    if node is None or isinstance(node, bool):
        return _NOTHING
    if isinstance(node, TEXT_LIKE_TYPES):
        # before iterables: IntFlag members are iterable (since Python
        # 3.11) and yield themselves
        return _TEXT_LIKE
    if isinstance(node, Mapping):
        # iterating it would write its keys as text
        return _MAPPING
    if isinstance(node, Iterable):
        return _ITERABLE
    if isinstance(node, Expandable):
        # an element (a node with its own tags) starts a new escaping
        # scope; other Expandables produce content of the enclosing one
        if isinstance(node, OpenRenderable):
            return _ELEMENT
        return _EXPANDABLE
    if isinstance(node, TextNode):
        return _TEXT_NODE
    if isinstance(node, (ClosedRenderable, OpenRenderable)):
        return _RENDERABLE
    return _NON_RENDERABLE

class BuildContext:
    def __init__(
        self,
        name: str,
        pages: list,
        dependencies: dict,
        site_data: dict,
        page_data: dict,
        misc_data: dict,
        page_group_data: dict,
        build_config: dict,
        processors: dict,
    ):
        self._build_phase = BuildPhase.INIT

        self._config: dict = {}
        if build_config is not None:
            self.update_config(build_config)

        self._current_page_path = None
        self._current_page = None
        self._name = name
        self._pages_dict = {}
        self._pages = pages
        self._dependencies = dependencies

        for page_def in self._pages:
            self._pages_dict[page_def.path] = page_def

        # stage -> pages in dependency order, for stages with dependencies
        self._page_order = self._resolve_page_order()

        self._site_data = site_data
        self._page_data = page_data
        self._misc_data = misc_data
        self._page_group_data = page_group_data
        self._built_pages: dict = {}
        self._expanded_pages: dict = {}
        self._rendered_pages: dict = {}
        self._exported_files: dict = {}

        # page group name -> {key: value}, as visible in the current stage
        self._published_data: dict = {}
        # changes made by this page group during the current stage
        self._published_outbox: dict = {}
        self._published_deletions: set = set()

        # "site_data"/"misc_data" -> {key: pickled value}, as received by
        # a worker process (see _remember_data_to_return()); None when
        # the data is not a copy
        self._data_before_build: Union[dict, None] = None

        self._processors = collect_processors(
            processors, PAGE_BUILD_PROCESSOR_STAGES
        )

    def _remember_data_to_return(self, cache: dict):
        """Remember site_data and misc_data as a worker process got them.

        In a worker process, each page group works on its own copy of
        the data. Returning all of it would let values that one page
        group never changed replace what other page groups changed, so
        complete_page_group_build() then returns only the top-level keys
        added or changed since this call.

        cache is shared by the subcontexts a worker receives together,
        which share one copy of the data, so it is pickled only once.
        Call this for all of them before any of them is built.
        """
        before = {}
        for name, data in (
            ("site_data", self._site_data),
            ("misc_data", self._misc_data),
        ):
            if self.get_config_value(
                "return_{}_after_page_build".format(name)
            ):
                if id(data) not in cache:
                    cache[id(data)] = _pickled_values_of(data)
                before[name] = cache[id(data)]
        self._data_before_build = before

    def _data_to_return(self, name: str, data: dict) -> dict:
        """data, or only its entries changed in this worker process."""
        if self._data_before_build is None:
            # the data is shared with the RootBuildContext
            return data
        return _changed_entries_of(data, self._data_before_build[name])

    def _unpicklable_part(self) -> Union[str, None]:
        """Name the part of this context that cannot be pickled, if any."""
        if _is_picklable(self):
            return None
        name = self._name
        for page_def in self._pages:
            if not _is_picklable(page_def.page):
                return "page '{}' of page group '{}'".format(
                    page_def.path, name
                )
        for stage, stage_processors in self._processors.items():
            for processor in stage_processors:
                if not _is_picklable(processor):
                    return "a '{}' processor of page group '{}'".format(
                        stage, name
                    )
        for key, value in self._config.items():
            if not _is_picklable(value):
                return "config value '{}' of page group '{}'".format(
                    key, name
                )
        for label, data in (
            ("page_group_data", self._page_group_data),
            ("site_data", self._site_data),
            ("misc_data", self._misc_data),
        ):
            for key, value in data.items():
                if not _is_picklable(value):
                    return "{}[{!r}] of page group '{}'".format(
                        label, key, name
                    )
        for path, data in self._page_data.items():
            for key, value in data.items():
                if not _is_picklable(value):
                    return "page_data[{!r}][{!r}] of page group '{}'".format(
                        path, key, name
                    )
        return "page group '{}'".format(name)

    def _run_processors(self, stage: str):
        for processor in self._processors[stage]:
            processor(self)

    def prepare_page_build(self) -> "BuildContext":
        self._set_build_phase(BuildPhase.PRE_PREPARE_PAGE_BUILD)
        self._run_processors("pre_prepare_page_build")

        self._set_build_phase(BuildPhase.PREPARE_PAGE_BUILD)
        for page_def in self._pages_in_order("prepare_page_build"):
            path, page = page_def.path, page_def.page
            with self._processing_page(path, page):
                page.prepare_page(self)

        self._set_build_phase(BuildPhase.POST_PREPARE_PAGE_BUILD)
        self._run_processors("post_prepare_page_build")

        return self

    def build_pages(self) -> "BuildContext":
        self._set_build_phase(BuildPhase.PRE_BUILD_PAGES)
        self._run_processors("pre_build_pages")

        self._set_build_phase(BuildPhase.BUILD_PAGES)
        for page_def in self._pages_in_order("build_pages"):
            path, page = page_def.path, page_def.page
            with self._processing_page(path, page):
                # resolved here, so that a layout factory sees the page
                # it makes a layout for in context.current_page_path
                layout = self._resolve_layout(path, page)
                built_page = layout.build(page, self)
                if built_page is None:
                    # None renders nothing elsewhere, but a layout that
                    # returns it most likely lacks a return statement
                    raise TypeError(
                        "{}.build() returned None for page '{}'; did you "
                        "forget to return the nodes? (return [] for an "
                        "empty page)".format(type(layout).__name__, path)
                    )
                # a generator can only be iterated once, but built pages are
                # walked by both the preparation and the expansion, so
                # generators are turned into lists at any depth
                built_page = materialize_iterators(built_page)
                self._built_pages[path] = built_page

        self._set_build_phase(BuildPhase.POST_BUILD_PAGES)
        self._run_processors("post_build_pages")

        return self

    def _resolve_page_order(self) -> dict:
        """Order pages of each stage that has dependencies.

        Raises UnknownDependencyGroupError or DependencyCycleError, so
        that bad dependencies are reported before any page is processed.
        """
        return resolve_page_order(self._name, self._pages, self._dependencies)

    def _pages_in_order(self, stage: str) -> list:
        """Pages of this context in the order they are processed in stage.

        Pages are processed in the order they were added, except that
        pages of a dependency group come after pages of the dependency
        groups it depends on.
        """
        return self._page_order.get(stage, self._pages)

    def _resolve_layout(self, path: str, page: Page) -> Layout:
        if not isinstance(page, Page):
            raise TypeError("page must be a Page, not {}".format(page.__class__.__name__))

        layout = page.layout
        l_src = "layout property of page"
        if not layout:
            layout = self.get_config_value("default_layout")
            l_src = "default_layout config of renderer"
        if not layout:
            # HTML5Layout calls page.head(), page.body() and
            # page.html_attributes(), so it is only a sensible fallback
            # for pages that have them (e.g. ones written like HTML5Page)
            if not all(hasattr(page, name) for name in HTML5_PAGE_METHODS):
                raise LayoutUndefinedError(
                    "page '{}' ({}) has no layout: give it a layout "
                    "property, set the 'default_layout' config, or make "
                    "it an HTML5Page".format(path, page.__class__.__name__)
                )
            layout = HTML5Layout()
            l_src = "fallback layout (HTML5Layout)"

        if not isinstance(layout, Layout) and callable(layout):
            if (
                isinstance(layout, type)
                and issubclass(layout, Layout)
                and not _is_layout_factory_class(layout)
            ):
                # a callable is a factory called with the context, so a
                # Layout class given instead of an instance would fail
                # with a TypeError that does not say why, or get the
                # context as its first optional argument
                raise TypeError(
                    "{} is the class {}, not a Layout instance; did you "
                    "mean {}()? (a Layout class is only called with the "
                    "build context if its constructor requires an "
                    "argument)".format(
                        l_src, layout.__name__, layout.__name__
                    )
                )
            # only a Layout class whose constructor requires an argument
            # (the context) gets here, but type checkers check a call of
            # type[Layout] against the constructor of Layout itself, which
            # takes none
            factory = cast("Callable[[BuildContext], Layout]", layout)
            layout = factory(self)

        if not isinstance(layout, Layout):
            raise ValueError(
                "resolved layout (from {}) is not a Layout instance".format(
                    l_src
                )
            )

        return layout

    def prepare_page_expansion(self) -> "BuildContext":
        self._set_build_phase(BuildPhase.PRE_PREPARE_PAGE_EXPANSION)
        self._run_processors("pre_prepare_page_expansion")

        self._set_build_phase(BuildPhase.PREPARE_PAGE_EXPANSION)
        for page_def in self._pages_in_order("prepare_page_expansion"):
            path, page = page_def.path, page_def.page
            with self._processing_page(path, page):
                prepare_nodes(self.get_built_page(path), self)

        self._set_build_phase(BuildPhase.POST_PREPARE_PAGE_EXPANSION)
        self._run_processors("post_prepare_page_expansion")

        return self

    def expand_pages(self):
        self._set_build_phase(BuildPhase.PRE_EXPAND_PAGES)
        self._run_processors("pre_expand_pages")

        self._set_build_phase(BuildPhase.EXPAND_PAGES)
        for page_def in self._pages_in_order("expand_pages"):
            path, page = page_def.path, page_def.page
            with self._processing_page(path, page):
                self._expanded_pages[path] = self._expand_page(
                    self.get_built_page(path)
                )

        self._set_build_phase(BuildPhase.POST_EXPAND_PAGES)
        self._run_processors("post_expand_pages")

        return self

    def _expand_page(self, page_built: Any) -> RenderNode:
        root_node = RenderNode(None)
        curr = root_node

        # the built page is handled like any other content, so it can be
        # a list of nodes, a single node (e.g. an Html element), a str or
        # a callable
        stack = collections.deque([page_built])

        # how a node is handled depends only on its type, so each type is
        # classified once per page instead of running the (slower) checks
        # against ABCs for every node
        kinds: dict = {}
        # escape settings of the enclosing element, applied to its text
        # however it is given (directly, in lists, from callables, ...);
        # None means the default of the config
        escape_ampersands, escape_tag_delimiters = None, None
        while stack:
            node = stack.pop()
            node_type = type(node)
            kind = kinds.get(node_type)
            if kind is None:
                kind = kinds[node_type] = _node_kind(node)
            if kind is _DELIMITER:
                # a delimiter ends the content of a node below the root,
                # so the node always has a parent
                curr = cast(RenderNode, curr._parent)
                escape_ampersands, escape_tag_delimiters = (
                    node.saved_escaping
                )
            elif kind is _TEXT:
                render_node = RenderNode(TextNode(
                    node,
                    escape_ampersands=escape_ampersands,
                    escape_tag_delimiters=escape_tag_delimiters,
                ))
                render_node._parent = curr
                curr._children.append(render_node)
            elif kind is _ELEMENT or kind is _EXPANDABLE:
                r = node.expand(self)
                stack.append(_StackDelimiter(
                    (escape_ampersands, escape_tag_delimiters)
                ))
                if kind is _ELEMENT:
                    # nested elements use their own settings, not the
                    # ones of the enclosing element
                    escape_ampersands, escape_tag_delimiters = (
                        escape_settings_of(node)
                    )
                next_render_node = RenderNode(node)
                next_render_node._parent = curr
                curr._children.append(next_render_node)
                curr = next_render_node
                stack.append(r)
            elif kind is _TEXT_NODE:
                render_node = RenderNode(text_node_with_escaping(
                    node, escape_ampersands, escape_tag_delimiters
                ))
                render_node._parent = curr
                curr._children.append(render_node)
            elif kind is _RENDERABLE:
                next_render_node = RenderNode(node)
                next_render_node._parent = curr
                curr._children.append(next_render_node)
            elif kind is _ITERABLE:
                for n in reversed(_as_sequence(node)):
                    stack.append(n)
            elif kind is _CALLABLE:
                stack.append(node(self))
            elif kind is _NOTHING:
                # e.g. None or False from "is_new and Badge()"
                continue
            elif kind is _TEXT_LIKE:
                render_node = RenderNode(TextNode(
                    text_of_value(node),
                    escape_ampersands=escape_ampersands,
                    escape_tag_delimiters=escape_tag_delimiters,
                ))
                render_node._parent = curr
                curr._children.append(render_node)
            elif kind is _MAPPING:
                raise NonRenderableNodeError(
                    "a {} was given as content in page '{}'; {}".format(
                        type(node).__name__,
                        self._current_page_path,
                        MAPPING_CONTENT_HINT,
                    )
                )
            elif kind is _CLASS:
                raise NonRenderableNodeError(
                    "the class {} was given as a node in page '{}'; did you "
                    "mean {}()?".format(
                        node.__name__, self._current_page_path, node.__name__
                    )
                )
            else:
                self._raise_non_renderable(node)

        return root_node

    def _raise_non_renderable(self, node):
        raise NonRenderableNodeError(
            "an object of type {} cannot be used as a node in page '{}' "
            "(only str, numbers, dates, times, None, booleans, nodes, "
            "callables and iterables of them can be; convert it to a str "
            "first)".format(
                type(node).__name__, self._current_page_path
            )
        )

    def render_pages(self):
        self._set_build_phase(BuildPhase.PRE_RENDER_PAGES)
        self._run_processors("pre_render_pages")

        self._set_build_phase(BuildPhase.RENDER_PAGES)
        for page_def in self._pages_in_order("render_pages"):
            path, page = page_def.path, page_def.page
            with self._processing_page(path, page):
                self._rendered_pages[path] = self._render_page(path, page)

        self._set_build_phase(BuildPhase.POST_RENDER_PAGES)
        self._run_processors("post_render_pages")

        return self

    def _render_page(self, path: str, page: Any):
        root_node = self.get_expanded_page(path)
        render_result = root_node.render(self)
        return render_result

    def export_pages(self) -> "BuildContext":
        self._set_build_phase(BuildPhase.PRE_EXPORT_PAGES)
        self._run_processors("pre_export_pages")

        self._set_build_phase(BuildPhase.EXPORT_PAGES)
        for page_def in self._pages_in_order("export_pages"):
            path, page = page_def.path, page_def.page
            with self._processing_page(path, page):
                page.export_page(self)

        self._set_build_phase(BuildPhase.POST_EXPORT_PAGES)
        self._run_processors("post_export_pages")

        return self

    def finalize_page_build(self) -> "BuildContext":
        self._set_build_phase(BuildPhase.PRE_FINALIZE_PAGE_BUILD)
        self._run_processors("pre_finalize_page_build")

        self._set_build_phase(BuildPhase.FINALIZE_PAGE_BUILD)
        for page_def in self._pages_in_order("finalize_page_build"):
            path, page = page_def.path, page_def.page
            with self._processing_page(path, page):
                page.finalize_page(self)

        self._set_build_phase(BuildPhase.POST_FINALIZE_PAGE_BUILD)
        self._run_processors("post_finalize_page_build")

        return self

    def write_exported_files(self, export_root_path: Union[str, None] = None):
        if export_root_path is None:
            export_root_path = self.get_config_value("export_root_path")
        write_files_to_directory(self._exported_files, export_root_path)

    def _set_build_phase(self, phase: BuildPhase):
        if not isinstance(phase, BuildPhase):
            raise TypeError("phase must be a BuildPhase, not {}".format(phase.__class__.__name__))
        self._build_phase = phase

    def _set_current_page(self, path, page):
        self._current_page_path = path
        self._current_page = page

    def _unset_current_page(self):
        self._current_page_path = None
        self._current_page = None

    @contextlib.contextmanager
    def _processing_page(self, path, page):
        """Make page the current page while the with block runs.

        The current page is unset even if the block raises, so the
        context never reports a page that is no longer being processed.
        """
        self._set_current_page(path, page)
        try:
            yield
        finally:
            self._unset_current_page()

    @property
    def name(self):
        return self._name

    @property
    def site_data(self):
        return self._site_data

    @property
    def page_data(self):
        current_page_path = self._current_page_path
        if current_page_path is None:
            raise NoCurrentPageError("no page is currently being built in this context")
        return self._page_data[current_page_path]

    @property
    def misc_data(self):
        return self._misc_data

    @property
    def page_group_data(self):
        """Data of this page group, as given to the Site or PageGroup.

        Each page group build gets its own shallow copy. It is returned
        to the RootBuildContext after the page build only if
        return_page_group_data_after_page_build is enabled, and the data
        given to the Site or PageGroup is never replaced by it, so later
        builds start from that data again. Changes to nested objects are
        an exception: without worker processes they are made to the
        objects given to the Site (with them, to copies), so do not rely
        on them.
        """
        return self._page_group_data

    def get_site_data(self):
        return self._site_data

    def get_page_data(self, page_path: Union[str, None] = None):
        if page_path is None:
            if self._current_page_path is None:
                raise NoCurrentPageError(
                    "no page is currently being built in this context"
                )
            return self._page_data[self._current_page_path]
        if not isinstance(page_path, str):
            raise TypeError("path to a page must be a str")
        return self._page_data[page_path]

    def get_misc_data(self):
        return self._misc_data

    def get_page_group_data(self):
        """Same as page_group_data."""
        return self._page_group_data

    @property
    def build_phase(self):
        return self._build_phase

    @property
    def current_page(self) -> Union[Page, None]:
        """The page being processed, or None.

        It is None outside the processing of a page, e.g. in processors.
        """
        return self._current_page

    @property
    def current_page_path(self) -> Union[str, None]:
        """The path of the page being processed, or None.

        It is None outside the processing of a page, e.g. in processors.
        """
        return self._current_page_path

    def publish(self, key: str, value: Any):
        """Publish a value to all page groups.

        The value is stored in this page group's namespace of the
        published data, so page groups never overwrite each other's
        values. It becomes visible (to every page group, including this
        one) when the current build stage is finished, and it can be
        read with get_published() or published_data.

        Only published values are shared between page groups when
        parallel builds use worker processes, so they must be picklable,
        and other page groups receive copies of them. With the "thread"
        parallel build backend or without parallel builds, the same
        object is shared instead.

        Without the "lockstep" build strategy, page groups are built
        independently, so values published by other page groups are not
        visible during the page build. They are still collected into the
        RootBuildContext after the page build.
        """
        if not isinstance(key, str):
            raise TypeError(
                "key must be a str, not {}".format(key.__class__.__name__)
            )
        self._published_outbox[key] = value
        self._published_deletions.discard(key)

    def unpublish(self, key: str):
        """Remove a value published by this page group.

        Like publish(), the removal takes effect when the current build
        stage is finished.
        """
        if not isinstance(key, str):
            raise TypeError(
                "key must be a str, not {}".format(key.__class__.__name__)
            )
        self._published_outbox.pop(key, None)
        self._published_deletions.add(key)

    def get_published(
        self,
        key: str,
        page_group: Union[str, None] = None,
        default: Any = _NO_DEFAULT,
    ):
        """Get a published value.

        If page_group is None, the value published by this page group is
        returned. Raises KeyError if the value is not published (or not
        visible yet) and no default is given.
        """
        if page_group is None:
            page_group = self._name
        namespace = self._published_data.get(page_group, {})
        if key in namespace:
            return namespace[key]
        if default is _NO_DEFAULT:
            raise KeyError(
                "page group '{}' has not published '{}'".format(
                    page_group, key
                )
            )
        return default

    @property
    def published_data(self) -> Mapping:
        """Read-only view of published data: {page group: {key: value}}.

        This reflects values published until the end of the previous
        build stage.
        """
        return _read_only_published_view(self._published_data)

    def _take_published_changes(self):
        """Return and clear changes published during the current stage.

        Returns None if nothing has changed. Otherwise, returns a tuple
        of (updated values, deleted keys).
        """
        if not self._published_outbox and not self._published_deletions:
            return None
        changes = (self._published_outbox, self._published_deletions)
        self._published_outbox = {}
        self._published_deletions = set()
        return changes

    def _apply_published_changes(self, changes_by_page_group: Mapping):
        apply_published_changes(self._published_data, changes_by_page_group)

    def _sync_own_published_changes(self):
        changes = self._take_published_changes()
        if changes is not None:
            self._apply_published_changes({self._name: changes})

    def build_page_group(self) -> dict:
        for stage in PAGE_BUILD_STAGES:
            getattr(self, stage)()
            self._sync_own_published_changes()
        return self.complete_page_group_build()

    def complete_page_group_build(self) -> dict:
        """Write exported files if configured, and return build results.

        This must be called after all page build stages are finished.
        The returned dict always contains the name of this context, and
        the other entries are included according to the
        return_*_after_page_build config values.
        """
        if self.get_config_value("auto_write_exported_page_build_files"):
            self.write_exported_files()

        result = {
            "name": self.name,
            "published_data": dict(self._published_data.get(self._name, {})),
            # always included (paths only, not contents), so that the
            # RootBuildContext can detect export path collisions between
            # page groups
            "exported_paths": list(self._exported_files),
        }
        if self.get_config_value("return_site_data_after_page_build"):
            result["site_data"] = self._data_to_return(
                "site_data", self._site_data
            )
        if self.get_config_value("return_page_data_after_page_build"):
            # only the data of this page group's own pages: with worker
            # processes, the entries of other pages are stale copies,
            # and merging them would overwrite what their own page
            # groups wrote
            result["page_data"] = {
                path: self._page_data[path]
                for path in self._pages_dict
                if path in self._page_data
            }
        if self.get_config_value("return_page_group_data_after_page_build"):
            result["page_group_data"] = self._page_group_data
        if self.get_config_value("return_misc_data_after_page_build"):
            result["misc_data"] = self._data_to_return(
                "misc_data", self._misc_data
            )
        if self.get_config_value("return_built_pages_after_page_build"):
            result["built_pages"] = self._built_pages
        if self.get_config_value("return_expanded_pages_after_page_build"):
            result["expanded_pages"] = self._expanded_pages
        if self.get_config_value("return_rendered_pages_after_page_build"):
            result["rendered_pages"] = self._rendered_pages
        if self.get_config_value("return_exported_files_after_page_build"):
            result["exported_files"] = self._exported_files

        return result

    def get_config_value(self, key: str):
        if not isinstance(key, str):
            raise TypeError("key must be a str")
        if key not in BUILD_CONTEXT_CONFIG_KEYS:
            raise ValueError("unknown config key: {}".format(key))
        if key in self._config:
            return self._config[key]
        return getattr(DefaultConfig, key)()

    def update_config(
        self,
        config_values: Mapping,
        ignore_invalid_keys: bool = False
    ):
        if not isinstance(config_values, Mapping):
            raise TypeError("config_values must be a mapping")
        for k, v in config_values.items():
            if k not in BUILD_CONTEXT_CONFIG_KEYS:
                if ignore_invalid_keys:
                    continue
                raise ValueError("unknown config key: {}".format(k))
            self._config[k] = v

    def get_page_definition(
        self, page_path: Union[str, None] = None
    ) -> PageDefinition:
        """Return the PageDefinition of the page at page_path.

        If page_path is None, the current page is used (see
        current_page_path), and NoCurrentPageError is raised if there
        is none. Only pages of this page group can be looked up, because
        page groups may be built in different processes.
        """
        if page_path is None:
            if self._current_page_path is None:
                raise NoCurrentPageError(
                    "no page is currently being built in this context"
                )
            page_path = self._current_page_path
        elif not isinstance(page_path, str):
            raise TypeError("path to a page must be a str")
        if page_path not in self._pages_dict:
            raise KeyError(
                "no page at '{}' in page group '{}' (during the page build, "
                "a context only has the pages of its own page group; use "
                "publish() to share data between page groups)".format(
                    page_path, self._name
                )
            )
        return self._pages_dict[page_path]

    def get_page(self, page_path: Union[str, None] = None) -> Page:
        """Return the Page at page_path (or the current Page if None)."""
        return self.get_page_definition(page_path).page

    def get_page_definitions(self) -> list:
        """Return PageDefinitions of the pages of this page group."""
        return self._pages.copy()

    def get_pages(self) -> list:
        """Return the Pages of this page group."""
        return [x.page for x in self._pages]

    def get_page_paths(self):
        return [x.path for x in self._pages]

    def has_page(self, page_path: str):
        if not isinstance(page_path, str):
            raise TypeError("path to a page must be a str")
        return page_path in self._pages_dict

    def get_built_page(self, page_path: str):
        return self._built_pages[page_path]

    def get_built_pages(self):
        return self._built_pages.copy()

    def get_built_page_paths(self):
        return list(self._built_pages.keys())

    def is_built_page_path(self, page_path: str):
        return page_path in self._built_pages

    def get_expanded_page(self, page_path: str):
        return self._expanded_pages[page_path]

    def get_expanded_pages(self):
        return self._expanded_pages.copy()

    def get_expanded_page_paths(self):
        return list(self._expanded_pages.keys())

    def is_expanded_page_path(self, page_path: str):
        return page_path in self._expanded_pages

    def get_rendered_page(self, page_path: str):
        return self._rendered_pages[page_path]

    def get_rendered_pages(self):
        return self._rendered_pages.copy()

    def get_rendered_page_paths(self):
        return list(self._rendered_pages.keys())

    def is_rendered_page_path(self, page_path: str):
        return page_path in self._rendered_pages

    def export_file(
        self,
        export_path: str,
        data: Any,
    ):
        """Export data as the file at export_path under the export root.

        The file is written later, depending on the
        auto_write_exported_page_build_files and
        auto_write_exported_site_build_files config: a str as UTF-8;
        bytes, bytearray and memoryview as they are; any other value as
        JSON.
        """
        normalized_export_path = normalize_export_path(export_path)
        data = _own_export_data(data)
        if normalized_export_path in self._exported_files:
            raise ExportPathCollisionError(
                "attempted to export a page to '{}', but another file is "
                "already exported to that path".format(normalized_export_path)
            )
        self._exported_files[normalized_export_path] = data

    def get_exported_file(self, export_path: str):
        return self._exported_files[normalize_export_path(export_path)]

    def get_exported_files(self):
        return self._exported_files.copy()

    def get_exported_file_paths(self):
        return list(self._exported_files.keys())

    def is_exported_file_path(self, export_path: str):
        return normalize_export_path(export_path) in self._exported_files

def build_page_group(subcontext: BuildContext):
    return subcontext.build_page_group()

def sendable_exception(exc: BaseException) -> BaseException:
    """Return exc, or a stand-in if it cannot cross a process boundary.

    An exception is sent to the main process by pickling it there and
    rebuilding it here. Both can fail (e.g. it holds a lock, or its
    __init__ needs other arguments than the ones it keeps), and the
    original error would then be lost, replaced by an error about
    pickling. So exc is tried first, and a WorkerExceptionError with
    its type and message is returned instead if it does not survive
    the round trip.
    """
    try:
        pickle.loads(pickle.dumps(exc))
        return exc
    except Exception:
        pass
    try:
        message = str(exc)
    except Exception:
        message = "(the message could not be read)"
    return WorkerExceptionError(
        "{}.{}: {}".format(
            type(exc).__module__, type(exc).__qualname__, message
        )
    )

def _is_picklable(value) -> bool:
    try:
        pickle.dumps(value)
        return True
    except Exception:
        return False

def _pickled_values_of(data: Mapping) -> dict:
    """Return {key: pickled value} for each top-level key of data.

    Values that cannot be pickled are left out, so they always count as
    changed (see _changed_entries_of()).
    """
    pickled = {}
    for key, value in data.items():
        try:
            pickled[key] = pickle.dumps(value)
        except Exception:
            pass
    return pickled

def _changed_entries_of(data: Mapping, pickled_before: dict) -> dict:
    """Return the entries of data added or changed since pickled_before.

    A value counts as unchanged if it pickles to the same bytes as
    before, which an unchanged object does. Changes inside nested
    objects are found too, and a value that pickles differently without
    being changed is only returned when it need not be.
    """
    changed = {}
    for key, value in data.items():
        before = pickled_before.get(key)
        if before is not None:
            try:
                if pickle.dumps(value) == before:
                    continue
            except Exception:
                pass
        changed[key] = value
    return changed

def _unpicklable_part_of(result: dict) -> str:
    """Name the part of a build result that cannot be pickled."""
    name = result["name"]
    for key, value in result.get("published_data", {}).items():
        if not _is_picklable(value):
            return "value published as '{}' by page group '{}'".format(
                key, name
            )
    for entry, value in result.items():
        if isinstance(value, Mapping):
            for key, item in value.items():
                if not _is_picklable(item):
                    return "{}[{!r}] of page group '{}'".format(
                        entry, key, name
                    )
        elif not _is_picklable(value):
            return "{} of page group '{}'".format(entry, name)
    return "build result of page group '{}'".format(name)

def _pickle_build_result(result: dict) -> bytes:
    try:
        return pickle.dumps(result)
    except Exception as exc:
        raise TypeError(
            "{} cannot be sent to the main process: {}".format(
                _unpicklable_part_of(result), exc
            )
        ) from exc

def load_build_result(page_group: str, data: bytes) -> dict:
    """Load a build result pickled by _independent_worker()."""
    try:
        return pickle.loads(data)
    except Exception as exc:
        raise RuntimeError(
            "build result of page group '{}' was sent by its worker "
            "process, but could not be loaded in the main process: "
            "{}: {}".format(page_group, type(exc).__name__, exc)
        ) from exc

def send_page_groups(conn, subcontexts: list):
    """Send subcontexts to a worker process through conn.

    They are pickled here, rather than by conn.send() or as arguments of
    the Process, so that pages, processors, config values and data that
    cannot be pickled are reported with the page group they belong to,
    whatever the start method of the worker (with "fork", Process
    arguments are not pickled, so they would not be checked at all).

    Raises TypeError if a page group cannot be pickled, and OSError
    (e.g. BrokenPipeError) if the worker cannot be reached.
    """
    try:
        data = ForkingPickler.dumps(subcontexts)
    except Exception as exc:
        part = None
        for subcontext in subcontexts:
            part = subcontext._unpicklable_part()
            if part is not None:
                break
        if part is None:
            part = "page groups {}".format(
                ", ".join("'{}'".format(c.name) for c in subcontexts)
            )
        raise TypeError(
            "{} cannot be sent to a worker process: {}: {} (to build with "
            "the \"process\" parallel build backend, pages, processors, "
            "config values and data must be picklable)".format(
                part, type(exc).__name__, exc
            )
        ) from exc
    conn.send_bytes(data)

def receive_page_groups(subcontexts: list) -> list:
    """Prepare subcontexts that a worker process received to be built."""
    cache: dict = {}
    for subcontext in subcontexts:
        subcontext._remember_data_to_return(cache)
    return subcontexts

def _independent_worker(conn):
    """Build page groups sent by the main process, one chunk at a time.

    Commands received through conn:
        [subcontext, ...] -> build the page groups, and reply ("ok",
            [(page group name, pickled build result), ...])
        None -> exit
    Any exception is replied as ("error", exception, traceback) and ends
    the worker.

    Build results are pickled here and loaded by the main process itself
    (see load_build_result()), not by the connection. This way, a result
    that cannot be pickled is reported with the value that caused it,
    and one that cannot be loaded is reported by the main process (in
    multiprocessing.Pool, such a result stops the thread that collects
    results, and the build waits forever).
    """
    try:
        while True:
            subcontexts = conn.recv()
            if subcontexts is None:
                return
            receive_page_groups(subcontexts)
            results = []
            for subcontext in subcontexts:
                result = subcontext.build_page_group()
                results.append((result["name"], _pickle_build_result(result)))
            conn.send(("ok", results))
    except BaseException as exc:
        tb = traceback.format_exc()
        conn.send(("error", sendable_exception(exc), tb))
    finally:
        conn.close()

def raise_worker_error(exc: BaseException, tb: str, where: str):
    """Raise exc received from a worker, with its traceback as the cause."""
    raise exc from RuntimeError("in {}:\n{}".format(where, tb))

def take_published_changes_of(subcontexts) -> dict:
    """Collect {page group: changes} published by subcontexts this stage."""
    changes_by_page_group = {}
    for subcontext in subcontexts:
        changes = subcontext._take_published_changes()
        if changes is not None:
            changes_by_page_group[subcontext.name] = changes
    return changes_by_page_group

def exported_paths_of(subcontexts) -> dict:
    """Collect {page group: [exported path, ...]} of subcontexts."""
    return {
        subcontext.name: list(subcontext._exported_files)
        for subcontext in subcontexts
    }

def _send_published_changes(conn, changes_by_page_group, exported_paths=None):
    try:
        conn.send(("ok", (changes_by_page_group, exported_paths)))
    except Exception as exc:
        # find out which value could not be sent for a better message
        for page_group, (updates, _) in changes_by_page_group.items():
            for key, value in updates.items():
                try:
                    pickle.dumps(value)
                except Exception:
                    raise TypeError(
                        "value published as '{}' by page group '{}' cannot "
                        "be sent to other worker processes: {}".format(
                            key, page_group, exc
                        )
                    ) from exc
        raise

def _lockstep_worker(conn):
    """Run lockstep build stages on subcontexts owned by this process.

    The subcontexts (sent with send_page_groups() before any command)
    stay in this process for the whole build, so only commands and
    published data cross the process boundary between stages. The full
    build results are sent back only once, after all stages are done.

    Commands received through conn:
        ("stage", name, changes) -> apply published changes from the
            previous stage, run the stage, and reply ("ok", (changes
            published by subcontexts of this worker during the stage,
            exported paths)). Exported paths are {page group: [path]}
            after the stages in EXPORT_PATH_CHECK_STAGES and None after
            other stages, so that collisions are detected before any
            file is written.
        ("complete", changes) -> apply published changes, and reply
            ("ok", [result dict per subcontext])
        None -> exit
    Any exception is replied as ("error", exception, traceback) and ends
    the worker.
    """
    try:
        subcontexts = receive_page_groups(conn.recv())
        while True:
            command = conn.recv()
            if command is None:
                return
            kind = command[0]
            if kind == "stage":
                _, stage, changes = command
                if stage not in PAGE_BUILD_STAGES:
                    raise ValueError("unknown stage: {!r}".format(stage))
                for c in subcontexts:
                    c._apply_published_changes(changes)
                for c in subcontexts:
                    getattr(c, stage)()
                _send_published_changes(
                    conn,
                    take_published_changes_of(subcontexts),
                    exported_paths_of(subcontexts)
                    if stage in EXPORT_PATH_CHECK_STAGES else None,
                )
            elif kind == "complete":
                _, changes = command
                for c in subcontexts:
                    c._apply_published_changes(changes)
                conn.send(
                    ("ok", [c.complete_page_group_build() for c in subcontexts])
                )
            else:
                raise ValueError("unknown command: {!r}".format(command))
    except BaseException as exc:
        tb = traceback.format_exc()
        conn.send(("error", sendable_exception(exc), tb))
    finally:
        conn.close()
