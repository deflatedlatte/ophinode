import re
import sys
import copy
from typing import TYPE_CHECKING, Any, Union
if sys.version_info.major == 3 and sys.version_info.minor < 9:
    from typing import Iterable, Mapping
else:
    from collections.abc import Iterable, Mapping

from ..base import (
    Content,
    Expandable,
    Preparable,
    prepare_nodes,
    materialize_iterators,
    TEXT_LIKE_TYPES,
    text_of_value,
)
from ophinode.rendering.base import (
    ClosedRenderable,
    OpenRenderable,
)
from ophinode.exceptions import (
    InvalidAttributeNameError,
    InvalidAttributeValueError,
    InvalidCommentError,
)
from ophinode.exceptions.rendering import NonRenderableNodeError

if TYPE_CHECKING:
    from ophinode.builder.build_context import BuildContext

# Characters that an attribute name must not contain: controls, space,
# U+0022 ("), U+0027 ('), U+003E (>), U+002F (/), U+003D (=), and
# noncharacters (HTML Standard, "Attributes" in "The HTML syntax").
# U+003C (<) is also rejected, because HTML parsers report it as a parse
# error in attribute names. Control characters include tab, newline, form
# feed and carriage return, which would otherwise start a new attribute.
_INVALID_ATTRIBUTE_NAME_CHARACTER = re.compile(
    "[\x00-\x20\x7f-\x9f\"'<>/=\ufdd0-\ufdef{}]".format(
        "".join(
            chr(plane + 0xFFFE) + chr(plane + 0xFFFF)
            for plane in range(0, 0x110000, 0x10000)
        )
    )
)

# a dict (or another mapping) sets attributes when it is passed directly
# to an element; anywhere else in content, iterating it would write its
# keys as text, so it is refused with this explanation
MAPPING_CONTENT_HINT = (
    "a dict sets attributes only when it is passed directly to an "
    "element (e.g. Div({\"class\": \"x\"}, ...)), not inside lists, "
    "callables or children="
)

def attribute_name_from_keyword(name: str) -> str:
    """Turn a keyword argument name into an attribute name.

    Python names cannot contain hyphens and cannot be reserved words, so
    like other Python HTML libraries, leading and trailing underscores
    are removed (class_ or _for for "class" and "for"), and the
    remaining underscores become hyphens (data_id for "data-id").
    Names given in a dict (a positional argument or attributes=) are
    used as is, so an attribute with an underscore can still be set.
    """
    stripped = name.strip("_")
    if not stripped:
        return name
    return stripped.replace("_", "-")

# HTML attributes whose values include the keywords "true" and "false"
_TRUE_FALSE_ATTRIBUTES = frozenset((
    "contenteditable",
    "draggable",
    "spellcheck",
    "writingsuggestions",
))

def _is_true_false_attribute(name: str) -> bool:
    """Whether True and False are written as "true" and "false" in name.

    ARIA attributes and some HTML attributes (e.g. spellcheck) take the
    text "true" or "false". Written as a boolean attribute, False would
    leave the attribute out, which does not mean "false": the element
    then inherits the setting (e.g. spellchecking stays on), and an
    empty aria-hidden="" does not hide anything. Like React, ophinode
    writes booleans given to them as that text instead.
    """
    return name.startswith("aria-") or name in _TRUE_FALSE_ATTRIBUTES

class Node:
    pass

class TextNode(Node, ClosedRenderable):
    def __init__(
        self,
        text_content: str,
        *,
        escape_ampersands: Union[bool, None] = None,
        escape_tag_delimiters: Union[bool, None] = None,
        prevent_auto_newline_before_me: Union[bool, None] = None,
        prevent_auto_newline_after_me: Union[bool, None] = None,
    ):
        self._text_content = text_content
        self._escape_ampersands = escape_ampersands
        self._escape_tag_delimiters = escape_tag_delimiters
        self._prevent_auto_newline_before_me = prevent_auto_newline_before_me
        self._prevent_auto_newline_after_me = prevent_auto_newline_after_me

    def render(self, context: "BuildContext") -> str:
        text_content = self._text_content

        escape_ampersands = self._escape_ampersands
        if escape_ampersands is None:
            escape_ampersands = context.get_config_value(
                "html_default_escape_ampersands"
            )
        if escape_ampersands:
            text_content = text_content.replace("&", "&amp;")

        escape_tag_delimiters = self._escape_tag_delimiters
        if escape_tag_delimiters is None:
            escape_tag_delimiters = context.get_config_value(
                "html_default_escape_tag_delimiters"
            )
        if escape_tag_delimiters:
            text_content = text_content.replace("<", "&lt;").replace(">", "&gt;")

        return text_content

    @property
    def text_content(self) -> str:
        "The text of this node, before escaping."
        return self._text_content

    def escape_ampersands(self, value: bool = True):
        self._escape_ampersands = bool(value)
        return self

    def escape_tag_delimiters(self, value: bool = True):
        self._escape_tag_delimiters = bool(value)
        return self

    @property
    def prevent_auto_newline_before_me(self):
        if self._prevent_auto_newline_before_me is not None:
            return self._prevent_auto_newline_before_me
        return True

    @property
    def prevent_auto_newline_after_me(self):
        if self._prevent_auto_newline_after_me is not None:
            return self._prevent_auto_newline_after_me
        return False

class HTML5Doctype(Node, ClosedRenderable):
    def __init__(
        self,
        *,
        prevent_auto_newline_before_me: Union[bool, None] = None,
        prevent_auto_newline_after_me: Union[bool, None] = None,
    ):
        self._prevent_auto_newline_before_me = prevent_auto_newline_before_me
        self._prevent_auto_newline_after_me = prevent_auto_newline_after_me

    def render(self, context: "BuildContext") -> str:
        return "<!doctype html>"

    @property
    def prevent_auto_newline_before_me(self):
        if self._prevent_auto_newline_before_me is not None:
            return self._prevent_auto_newline_before_me
        return False

    @property
    def prevent_auto_newline_after_me(self):
        if self._prevent_auto_newline_after_me is not None:
            return self._prevent_auto_newline_after_me
        return False

class CDATASection(Node, OpenRenderable, Expandable, Preparable):
    def __init__(
        self,
        *args: Content,
        auto_newline_for_children: Union[bool, None] = None,
        pad_newline_after_opening: Union[bool, None] = None,
        pad_newline_before_closing: Union[bool, None] = None,
        prevent_auto_newline_before_me: Union[bool, None] = None,
        prevent_auto_newline_after_me: Union[bool, None] = None,
        auto_indent_for_children: Union[bool, None] = None,
    ):
        self._children = [materialize_iterators(arg) for arg in args]
        self._auto_newline_for_children = auto_newline_for_children
        self._pad_newline_after_opening = pad_newline_after_opening
        self._pad_newline_before_closing = pad_newline_before_closing
        self._prevent_auto_newline_before_me = prevent_auto_newline_before_me
        self._prevent_auto_newline_after_me = prevent_auto_newline_after_me
        self._auto_indent_for_children = auto_indent_for_children

    def prepare(self, context: "BuildContext") -> None:
        prepare_nodes(self._children, context)

    def expand(self, context: "BuildContext") -> Content:
        # the content of a CDATA section is never decoded, so it is
        # written as is; only "]]>" would end the section early, so it is
        # split into two sections
        content = collect_raw_text(self._children, context, "CDATA section")
        content = content.replace("]]>", "]]]]><![CDATA[>")
        return [
            TextNode(
                content, escape_ampersands=False, escape_tag_delimiters=False
            )
        ]

    def render_start(self, context: "BuildContext") -> str:
        return "<![CDATA["

    def render_end(self, context: "BuildContext") -> str:
        return "]]>"

    @property
    def children(self):
        return self._children

    @property
    def auto_newline_for_children(self):
        if self._auto_newline_for_children is not None:
            return self._auto_newline_for_children
        return False

    @property
    def pad_newline_after_opening(self):
        if self._pad_newline_after_opening is not None:
            return self._pad_newline_after_opening
        return False

    @property
    def pad_newline_before_closing(self):
        if self._pad_newline_before_closing is not None:
            return self._pad_newline_before_closing
        return False

    @property
    def prevent_auto_newline_before_me(self):
        if self._prevent_auto_newline_before_me is not None:
            return self._prevent_auto_newline_before_me
        return True

    @property
    def prevent_auto_newline_after_me(self):
        if self._prevent_auto_newline_after_me is not None:
            return self._prevent_auto_newline_after_me
        return False

    @property
    def auto_indent_for_children(self):
        if self._auto_indent_for_children is not None:
            return self._auto_indent_for_children
        return False

class Comment(Node, OpenRenderable, Expandable, Preparable):
    def __init__(
        self,
        *args: Content,
        auto_newline_for_children: Union[bool, None] = None,
        pad_newline_after_opening: Union[bool, None] = None,
        pad_newline_before_closing: Union[bool, None] = None,
        prevent_auto_newline_before_me: Union[bool, None] = None,
        prevent_auto_newline_after_me: Union[bool, None] = None,
        auto_indent_for_children: Union[bool, None] = None,
    ):
        self._children = [materialize_iterators(arg) for arg in args]
        self._auto_newline_for_children = auto_newline_for_children
        self._pad_newline_after_opening = pad_newline_after_opening
        self._pad_newline_before_closing = pad_newline_before_closing
        self._prevent_auto_newline_before_me = prevent_auto_newline_before_me
        self._prevent_auto_newline_after_me = prevent_auto_newline_after_me
        self._auto_indent_for_children = auto_indent_for_children

    def prepare(self, context: "BuildContext") -> None:
        prepare_nodes(self._children, context)

    def expand(self, context: "BuildContext") -> Content:
        # browsers do not decode character references in comments, and
        # tools read comment text (e.g. server side includes), so it is
        # written as is, however it is given; text that cannot appear in
        # a comment is refused, because there is no way to escape it
        content = collect_raw_text(self._children, context, "comment")
        check_comment_text(content)
        return [
            TextNode(
                content, escape_ampersands=False, escape_tag_delimiters=False
            )
        ]

    def render_start(self, context: "BuildContext") -> str:
        return "<!--"

    def render_end(self, context: "BuildContext") -> str:
        return "-->"

    @property
    def auto_newline_for_children(self):
        if self._auto_newline_for_children is not None:
            return self._auto_newline_for_children
        return False

    @property
    def pad_newline_after_opening(self):
        if self._pad_newline_after_opening is not None:
            return self._pad_newline_after_opening
        return False

    @property
    def pad_newline_before_closing(self):
        if self._pad_newline_before_closing is not None:
            return self._pad_newline_before_closing
        return False

    @property
    def prevent_auto_newline_before_me(self):
        if self._prevent_auto_newline_before_me is not None:
            return self._prevent_auto_newline_before_me
        return True

    @property
    def prevent_auto_newline_after_me(self):
        if self._prevent_auto_newline_after_me is not None:
            return self._prevent_auto_newline_after_me
        return False

    @property
    def auto_indent_for_children(self):
        if self._auto_indent_for_children is not None:
            return self._auto_indent_for_children
        return False

class Element(Node):
    # set by the constructors of subclasses; None for an escape setting
    # means the default of the config
    _attributes: dict
    _escape_ampersands: Union[bool, None]
    _escape_tag_delimiters: Union[bool, None]

    def render_attributes(self, context: "BuildContext") -> str:
        attribute_order = []
        keys = set(self._attributes)
        for k in ["id", "class", "style", "title"]:
            if k in keys:
                attribute_order.append(k)
                keys.remove(k)
        attribute_order += sorted(keys)

        rendered = []
        for k in attribute_order:
            if not k or _INVALID_ATTRIBUTE_NAME_CHARACTER.search(k):
                raise InvalidAttributeNameError(
                    "invalid attribute name: {!r}".format(k)
                )
            v = self._attributes[k]
            if v is None:
                # like False, None leaves the attribute out; use True for
                # an attribute without a value
                continue
            elif isinstance(v, bool):
                if _is_true_false_attribute(k):
                    # these take the text "true" or "false"; a bare
                    # attribute would mean neither
                    rendered.append(
                        "{}=\"{}\"".format(k, "true" if v else "false")
                    )
                elif v:
                    rendered.append("{}".format(k))
            else:
                escaped = self._attribute_value_text(k, v)
                if escaped is None:
                    # e.g. a class list whose items were all left out
                    continue

                escape_ampersands = self._escape_ampersands
                if escape_ampersands is None:
                    escape_ampersands = context.get_config_value(
                        "html_default_escape_ampersands"
                    )
                if escape_ampersands:
                    escaped = escaped.replace("&", "&amp;")

                escape_tag_delimiters = self._escape_tag_delimiters
                if escape_tag_delimiters is None:
                    escape_tag_delimiters = context.get_config_value(
                        "html_default_escape_tag_delimiters"
                    )
                if escape_tag_delimiters:
                    escaped = escaped.replace("<", "&lt;").replace(">", "&gt;")

                escaped = escaped.replace("\"", "&quot;")
                # a newline written as is would be indented along with
                # the tag it is in, which changes the value; parsers turn
                # "\r\n" and "\r" into "\n", so those become the same
                # character reference
                escaped = (
                    escaped.replace("\r\n", "\n")
                    .replace("\r", "\n")
                    .replace("\n", "&#10;")
                )
                rendered.append("{}=\"{}\"".format(k, escaped))

        return " ".join(rendered)

    def _attribute_value_text(self, name, value):
        """Return value as the text of attribute name.

        Strings, numbers, dates and times are written as text. For the
        class attribute, a list or a tuple of them is joined with spaces,
        leaving out None, booleans and empty strings (so that items like
        "is_active and 'active'" can be used); None is returned if no
        item is left. Other values raise InvalidAttributeValueError, so
        that a Python representation never ends up in a page.
        """
        if isinstance(value, str):
            return value
        if isinstance(value, TEXT_LIKE_TYPES):
            return text_of_value(value)
        if name == "class" and isinstance(value, (list, tuple)):
            parts = []
            for item in value:
                if item is None or isinstance(item, bool) or item == "":
                    continue
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, TEXT_LIKE_TYPES):
                    parts.append(text_of_value(item))
                else:
                    self._raise_invalid_attribute_value(name, item)
            return " ".join(parts) if parts else None
        self._raise_invalid_attribute_value(name, value)

    def _raise_invalid_attribute_value(self, name, value):
        raise InvalidAttributeValueError(
            "value of attribute '{}' of a <{}> element is of type {}, "
            "which cannot be written as text (use a str, a number, a date "
            "or a time{}; convert other values to a str first)".format(
                name,
                getattr(self, "tag", "?"),
                type(value).__name__,
                ", or a list of them for class" if name == "class" else "",
            )
        )

    @property
    def attributes(self):
        return self._attributes

    def escape_ampersands(self, value: bool = True):
        self._escape_ampersands = bool(value)
        return self

    def escape_tag_delimiters(self, value: bool = True):
        self._escape_tag_delimiters = bool(value)
        return self

class OpenElement(Element, OpenRenderable, Expandable, Preparable):
    tag = "div"
    render_mode = "block"

    def __init__(
        self,
        *args: Union[Mapping[str, Any], Content],
        cls: Any = None,
        className: Any = None,
        class_name: Any = None,
        htmlFor: Any = None,
        html_for: Any = None,
        htmlAs: Any = None,
        html_as: Any = None,
        htmlAsync: Any = None,
        html_async: Any = None,
        accept_charset: Any = None,
        escape_ampersands: Union[bool, None] = None,
        escape_tag_delimiters: Union[bool, None] = None,
        auto_newline_for_children: Union[bool, None] = None,
        pad_newline_after_opening: Union[bool, None] = None,
        pad_newline_before_closing: Union[bool, None] = None,
        prevent_auto_newline_before_me: Union[bool, None] = None,
        prevent_auto_newline_after_me: Union[bool, None] = None,
        auto_indent_for_children: Union[bool, None] = None,
        children: Union[Iterable[Content], None] = None,
        attributes: Union[Mapping[str, Any], None] = None,
        **kwargs: Any
    ):
        self._children = []
        self._attributes = {}
        for arg in args:
            if isinstance(arg, Mapping):
                for k, v in arg.items():
                    self._attributes[k] = v
            else:
                self._children.append(materialize_iterators(arg))
        if children is not None:
            if isinstance(
                children, (str, bytes, bytearray, memoryview, Mapping)
            ):
                # not a collection of nodes: iterating it would write its
                # characters, byte values or keys as text, so it is kept
                # as one child and handled like any other content (a str
                # is written as text, and the others raise)
                self._children.append(children)
            else:
                for c in children:
                    self._children.append(materialize_iterators(c))
        if attributes is not None:
            for k, v in attributes.items():
                self._attributes[k] = v
        for k, v in kwargs.items():
            self._attributes[attribute_name_from_keyword(k)] = v
        if cls is not None:
            self._attributes["class"] = cls
        if className is not None:
            self._attributes["class"] = className
        if class_name is not None:
            self._attributes["class"] = class_name
        if htmlFor is not None:
            self._attributes["for"] = htmlFor
        if html_for is not None:
            self._attributes["for"] = html_for
        if htmlAs is not None:
            self._attributes["as"] = htmlAs
        if html_as is not None:
            self._attributes["as"] = html_as
        if htmlAsync is not None:
            self._attributes["async"] = htmlAsync
        if html_async is not None:
            self._attributes["async"] = html_async
        if accept_charset is not None:
            self._attributes["accept-charset"] = accept_charset
        self._escape_ampersands = escape_ampersands
        self._escape_tag_delimiters = escape_tag_delimiters
        self._auto_newline_for_children = auto_newline_for_children
        self._pad_newline_after_opening = pad_newline_after_opening
        self._pad_newline_before_closing = pad_newline_before_closing
        self._prevent_auto_newline_before_me = prevent_auto_newline_before_me
        self._prevent_auto_newline_after_me = prevent_auto_newline_after_me
        self._auto_indent_for_children = auto_indent_for_children

    def prepare(self, context: "BuildContext") -> None:
        prepare_nodes(self._children, context)

    def expand(self, context: "BuildContext") -> Content:
        expansion: list = []
        for c in self._children:
            if isinstance(c, str):
                node = TextNode(c)
                if self._escape_ampersands is not None:
                    node.escape_ampersands(self._escape_ampersands)
                if self._escape_tag_delimiters is not None:
                    node.escape_tag_delimiters(self._escape_tag_delimiters)
                expansion.append(node)
            else:
                expansion.append(c)
        return expansion

    def render_start(self, context: "BuildContext") -> str:
        rendered_attributes = self.render_attributes(context)
        if rendered_attributes:
            return "<{} {}>".format(self.tag, rendered_attributes)
        return "<{}>".format(self.tag)

    def render_end(self, context: "BuildContext") -> str:
        return "</{}>".format(self.tag)

    @property
    def children(self):
        return self._children

    @property
    def auto_newline_for_children(self):
        if self._auto_newline_for_children is not None:
            return self._auto_newline_for_children
        return self.render_mode == "block"

    @property
    def pad_newline_after_opening(self):
        if self._pad_newline_after_opening is not None:
            return self._pad_newline_after_opening
        return self.render_mode == "block"

    @property
    def pad_newline_before_closing(self):
        if self._pad_newline_before_closing is not None:
            return self._pad_newline_before_closing
        return self.render_mode == "block"

    @property
    def prevent_auto_newline_before_me(self):
        if self._prevent_auto_newline_before_me is not None:
            return self._prevent_auto_newline_before_me
        return self.render_mode == "inline" or self.render_mode == "inline-preformatted"

    @property
    def prevent_auto_newline_after_me(self):
        if self._prevent_auto_newline_after_me is not None:
            return self._prevent_auto_newline_after_me
        return False

    @property
    def auto_indent_for_children(self):
        if self._auto_indent_for_children is not None:
            return self._auto_indent_for_children
        return self.render_mode == "inline" or self.render_mode == "block"

class ClosedElement(Element, ClosedRenderable):
    tag = "meta"
    render_mode = "block"

    def __init__(
        self,
        *args: Mapping[str, Any],
        cls: Any = None,
        className: Any = None,
        class_name: Any = None,
        htmlFor: Any = None,
        html_for: Any = None,
        htmlAs: Any = None,
        html_as: Any = None,
        htmlAsync: Any = None,
        html_async: Any = None,
        accept_charset: Any = None,
        escape_ampersands: Union[bool, None] = None,
        escape_tag_delimiters: Union[bool, None] = None,
        prevent_auto_newline_before_me: Union[bool, None] = None,
        prevent_auto_newline_after_me: Union[bool, None] = None,
        attributes: Union[Mapping[str, Any], None] = None,
        **kwargs: Any
    ):
        self._attributes = {}
        for arg in args:
            if isinstance(arg, Mapping):
                for k, v in arg.items():
                    self._attributes[k] = v
            else:
                raise TypeError(
                    "<{}> is a void element and cannot have content, but "
                    "a value of type {} was given; pass attributes as "
                    "keyword arguments or in a dict".format(
                        self.tag, type(arg).__name__
                    )
                )
        if attributes is not None:
            for k, v in attributes.items():
                self._attributes[k] = v
        for k, v in kwargs.items():
            self._attributes[attribute_name_from_keyword(k)] = v
        if cls is not None:
            self._attributes["class"] = cls
        if className is not None:
            self._attributes["class"] = className
        if class_name is not None:
            self._attributes["class"] = class_name
        if htmlFor is not None:
            self._attributes["for"] = htmlFor
        if html_for is not None:
            self._attributes["for"] = html_for
        if htmlAs is not None:
            self._attributes["as"] = htmlAs
        if html_as is not None:
            self._attributes["as"] = html_as
        if htmlAsync is not None:
            self._attributes["async"] = htmlAsync
        if html_async is not None:
            self._attributes["async"] = html_async
        if accept_charset is not None:
            self._attributes["accept-charset"] = accept_charset
        self._escape_ampersands = escape_ampersands
        self._escape_tag_delimiters = escape_tag_delimiters
        self._prevent_auto_newline_before_me = prevent_auto_newline_before_me
        self._prevent_auto_newline_after_me = prevent_auto_newline_after_me

    def render(self, context: "BuildContext") -> str:
        rendered_attributes = self.render_attributes(context)
        if rendered_attributes:
            return "<{} {}>".format(self.tag, rendered_attributes)
        return "<{}>".format(self.tag)

    @property
    def prevent_auto_newline_before_me(self):
        if self._prevent_auto_newline_before_me is not None:
            return self._prevent_auto_newline_before_me
        return self.render_mode != "block"

    @property
    def prevent_auto_newline_after_me(self):
        if self._prevent_auto_newline_after_me is not None:
            return self._prevent_auto_newline_after_me
        return False

def collect_raw_text(
    nodes: Content, context: "BuildContext", where: str
) -> str:
    """Turn the content of a raw text element into a single str.

    Elements like script and style (and CDATA sections) contain code or
    data, not HTML, so their content must not be escaped, however it is
    given. This collects it all as text: strings as they are, numbers,
    dates and times with str(), and the text of TextNodes; None and
    booleans are left out. Lists and other iterables are flattened,
    callables are called with context, and Expandables that are not
    elements are expanded, and their results are collected the same way.

    where names the element for error messages. Elements and other
    values that are not text raise NonRenderableNodeError.
    """
    parts = []
    stack = [nodes]
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            parts.append(node)
        elif node is None or isinstance(node, bool):
            continue
        elif isinstance(node, TEXT_LIKE_TYPES):
            parts.append(text_of_value(node))
        elif isinstance(node, TextNode):
            parts.append(node.text_content)
        elif isinstance(node, type):
            raise NonRenderableNodeError(
                "the class {} was given as content of a {}; did you mean "
                "{}()?".format(node.__name__, where, node.__name__)
            )
        elif isinstance(node, (ClosedRenderable, OpenRenderable)):
            raise NonRenderableNodeError(
                "a {} cannot be used as content of a {}, which can only "
                "contain text".format(type(node).__name__, where)
            )
        elif isinstance(node, Expandable):
            stack.append(node.expand(context))
        elif callable(node):
            stack.append(node(context))
        elif isinstance(node, (bytes, bytearray, memoryview)):
            raise NonRenderableNodeError(
                "an object of type {} cannot be used as content of a {}; "
                "convert it to a str first".format(type(node).__name__, where)
            )
        elif isinstance(node, Mapping):
            raise NonRenderableNodeError(
                "a {} was given as content of a {}; {}".format(
                    type(node).__name__, where, MAPPING_CONTENT_HINT
                )
            )
        elif isinstance(node, Iterable):
            # push in reverse, so that the content keeps its order
            stack.extend(reversed(list(node)))
        else:
            raise NonRenderableNodeError(
                "an object of type {} cannot be used as content of a {}; "
                "convert it to a str first".format(type(node).__name__, where)
            )
    return "".join(parts)

def escape_settings_of(node) -> tuple:
    """Return (escape_ampersands, escape_tag_delimiters) set on node.

    Each is True or False if set on node, or None if node uses the
    default. Nodes without escape settings return (None, None).
    """
    return (
        getattr(node, "_escape_ampersands", None),
        getattr(node, "_escape_tag_delimiters", None),
    )

def text_node_with_escaping(
    text_node, escape_ampersands, escape_tag_delimiters
):
    """Return text_node with the given escaping where it has none set.

    Escape settings set on text_node itself are kept. If anything has to
    change, a copy is returned, so that a TextNode shared by several
    pages is never modified.
    """
    own_ampersands = text_node._escape_ampersands
    own_tag_delimiters = text_node._escape_tag_delimiters
    new_ampersands = (
        own_ampersands if own_ampersands is not None else escape_ampersands
    )
    new_tag_delimiters = (
        own_tag_delimiters if own_tag_delimiters is not None
        else escape_tag_delimiters
    )
    if (
        new_ampersands is own_ampersands
        and new_tag_delimiters is own_tag_delimiters
    ):
        return text_node
    result = copy.copy(text_node)
    result._escape_ampersands = new_ampersands
    result._escape_tag_delimiters = new_tag_delimiters
    return result

def check_comment_text(text: str):
    """Raise InvalidCommentError if text cannot be the text of a comment.

    The text must not start with ">" or "->", contain "<!--", "-->" or
    "--!>", or end with "<!-" (HTML Standard, "Comments" in "The HTML
    syntax"); otherwise the comment would end early or be malformed.
    """
    problem = None
    if text.startswith(">") or text.startswith("->"):
        problem = "start with '>' or '->'"
    elif text.endswith("<!-"):
        problem = "end with '<!-'"
    else:
        for sequence in ("<!--", "-->", "--!>"):
            if sequence in text:
                problem = "contain '{}'".format(sequence)
                break
    if problem is not None:
        raise InvalidCommentError(
            "the text of a comment must not {}: {!r}".format(problem, text)
        )
