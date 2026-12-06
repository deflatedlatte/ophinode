from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Union

if TYPE_CHECKING:
    from ophinode.builder.build_context import BuildContext

class ClosedRenderable(ABC):
    @abstractmethod
    def render(self, context: "BuildContext") -> str:
        pass

    @property
    def prevent_auto_newline_before_me(self) -> bool:
        "Disallow inserting auto newline before this renderable."
        return False

    @property
    def prevent_auto_newline_after_me(self) -> bool:
        "Disallow inserting auto newline after this renderable."
        return False

class OpenRenderable(ABC):
    @abstractmethod
    def render_start(self, context: "BuildContext") -> str:
        pass

    @abstractmethod
    def render_end(self, context: "BuildContext") -> str:
        pass

    @property
    def auto_newline_for_children(self) -> bool:
        """Whether auto newline insertion is enabled for children.

        If True, a newline is inserted between each two children when
        rendering.
        """

        return False

    @property
    def pad_newline_after_opening(self) -> bool:
        """Insert newline after render_start().

        A newline is inserted only if the render result of children is
        a non-empty string, and auto newline is enabled in the current
        context.
        """

        return False

    @property
    def pad_newline_before_closing(self) -> bool:
        """Insert newline before render_end().

        A newline is inserted only if the render result of children is
        a non-empty string, and auto newline is enabled in the current
        context.
        """

        return False

    @property
    def prevent_auto_newline_before_me(self) -> bool:
        "Disallow inserting auto newline before this renderable."
        return False

    @property
    def prevent_auto_newline_after_me(self) -> bool:
        "Disallow inserting auto newline after this renderable."
        return False

    @property
    def auto_indent_for_children(self) -> bool:
        "Automatically insert indentation in front of each child."
        return False

    @property
    def drops_leading_newline(self) -> bool:
        """Whether HTML parsers drop a newline right after render_start().

        True for pre and textarea elements. Content that starts with a
        newline then gets an extra one, so that its own is kept.
        """
        return False

    @property
    def auto_indent_string(self) -> Union[str, None]:
        """A string to use as indentation before each child.

        If None, the parent's indentation string is used instead.
        """

        return None

