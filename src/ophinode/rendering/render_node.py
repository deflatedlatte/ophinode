import collections
from typing import TYPE_CHECKING, Union

from .base import OpenRenderable, ClosedRenderable

if TYPE_CHECKING:
    from ophinode.builder.build_context import BuildContext
    from ophinode.nodes.base import Expandable

class RenderNode:
    # value is None for the root; an Expandable that is not a renderable
    # renders nothing itself, so only its children (what it expanded to)
    # are rendered
    def __init__(
        self,
        value: Union[OpenRenderable, ClosedRenderable, "Expandable", None],
    ):
        self._value = value
        self._children: list = []
        self._parent: Union[RenderNode, None] = None

    @property
    def value(self):
        return self._value

    @property
    def children(self):
        return self._children

    @property
    def parent(self):
        return self._parent

    def render(self, context: "BuildContext") -> str:
        depth = 0

        render_stk: collections.deque = collections.deque()
        current_render: list = []

        renderables_stk: collections.deque = collections.deque()
        renderables_stk.append((self, False))

        no_auto_newline_count = 0
        no_auto_indent_count = 0
        auto_indent_string_stk: collections.deque = collections.deque()

        if context.get_config_value("disable_auto_newline_when_rendering"):
            no_auto_newline_count += 1
        if context.get_config_value("disable_auto_indent_when_rendering"):
            no_auto_indent_count += 1

        first_child = True
        auto_newline_blocked = False
        auto_indent_string = "".join(auto_indent_string_stk)
        while renderables_stk:
            render_node, revisited = renderables_stk.pop()
            v, c = render_node._value, render_node._children
            if isinstance(v, OpenRenderable):
                if revisited:
                    # flush the render result of children
                    children_content = "".join(current_render)
                    if (
                        v.drops_leading_newline
                        and children_content.startswith("\n")
                    ):
                        # parsers drop one newline after the start tag,
                        # so add one to keep the content's own
                        children_content = "\n" + children_content
                    elif (
                        children_content
                        and no_auto_newline_count == 0
                        and v.pad_newline_after_opening
                    ):
                        if no_auto_indent_count == 0:
                            prefix = "\n" + auto_indent_string
                        else:
                            prefix = "\n"
                        children_content = prefix + children_content
                    current_render = render_stk.pop()
                    current_render.append(children_content)
                    depth -= 1
                    auto_indent_string_stk.pop()
                    auto_indent_string = "".join(auto_indent_string_stk)

                    # render closing
                    text_content = v.render_end(context)
                    if (
                        text_content
                        and no_auto_newline_count == 0
                        and v.pad_newline_before_closing
                        and children_content
                    ):
                        text_content = "\n" + text_content
                    if not v.auto_newline_for_children:
                        no_auto_newline_count -= 1
                    if not v.auto_indent_for_children:
                        no_auto_indent_count -= 1
                    if no_auto_indent_count == 0 and text_content:
                        prefix = "\n" + auto_indent_string
                        text_content = prefix.join(text_content.split("\n"))
                    current_render.append(text_content)
                    first_child = False
                    if v.prevent_auto_newline_after_me:
                        auto_newline_blocked = True
                    else:
                        auto_newline_blocked = False
                else:
                    # render opening
                    text_content = v.render_start(context)
                    if (
                        text_content
                        and not first_child
                        and no_auto_newline_count == 0
                        and not v.prevent_auto_newline_before_me
                        and not auto_newline_blocked
                    ):
                        text_content = "\n" + text_content
                    if no_auto_indent_count == 0 and text_content:
                        prefix = "\n" + auto_indent_string
                        text_content = prefix.join(text_content.split("\n"))
                    current_render.append(text_content)
                    render_stk.append(current_render)
                    current_render = []
                    if not v.auto_newline_for_children:
                        no_auto_newline_count += 1
                    if not v.auto_indent_for_children:
                        no_auto_indent_count += 1
                    renderables_stk.append((render_node, True))
                    depth += 1
                    first_child = True
                    auto_newline_blocked = False
                    child_indent_string = v.auto_indent_string
                    if child_indent_string is None:
                        if auto_indent_string_stk:
                            child_indent_string = auto_indent_string_stk[-1]
                        else:
                            child_indent_string = context.get_config_value(
                                "default_auto_indent_string"
                            )
                    auto_indent_string_stk.append(child_indent_string)
                    auto_indent_string = "".join(auto_indent_string_stk)
            elif isinstance(v, ClosedRenderable):
                text_content = v.render(context)
                if (
                    text_content
                    and not first_child
                    and no_auto_newline_count == 0
                    and not v.prevent_auto_newline_before_me
                    and not auto_newline_blocked
                ):
                    text_content = "\n" + text_content
                if no_auto_indent_count == 0 and text_content:
                    prefix = "\n" + auto_indent_string
                    text_content = prefix.join(text_content.split("\n"))
                current_render.append(text_content)
                first_child = False
                if v.prevent_auto_newline_after_me:
                    auto_newline_blocked = True
                else:
                    auto_newline_blocked = False
            else:
                auto_newline_blocked = False
            if not revisited and c:
                for i in reversed(c):
                    renderables_stk.append((i, False))
        if context.get_config_value("append_newline_to_render_result"):
            current_render.append("\n")
        return "".join(current_render)

