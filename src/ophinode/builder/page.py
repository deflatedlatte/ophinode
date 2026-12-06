from typing import TYPE_CHECKING, Union

from ophinode.exceptions.site import NoCurrentPageError

if TYPE_CHECKING:
    from collections.abc import Callable
    from .build_context import BuildContext
    from .layout import Layout
    from .root_build_context import RootBuildContext

class Page:
    @property
    def layout(self) -> "Union[Layout, Callable[[BuildContext], Layout], None]":
        """The Layout of this page, a factory of one, or None.

        If None, the 'default_layout' config is used (see
        DefaultConfig.default_layout for factories).
        """
        return None

    @property
    def default_file_name(self):
        return None

    def prepare_site(self, context: "RootBuildContext"):
        pass

    def prepare_page(self, context: "BuildContext"):
        pass

    def export_page(self, context: "BuildContext"):
        page_path = context.current_page_path
        if page_path is None:
            raise NoCurrentPageError(
                "no page is currently being built in this context"
            )
        export_path = page_path

        page_default_file_name = self.default_file_name
        if page_default_file_name is None:
            page_default_file_name = context.get_config_value(
                "page_default_file_name"
            )
        if export_path.endswith("/") and page_default_file_name is not None:
            export_path += page_default_file_name

        render_result = context.get_rendered_page(page_path)
        context.export_file(export_path, render_result)

    def finalize_page(self, context: "BuildContext"):
        pass

    def finalize_site(self, context: "RootBuildContext"):
        pass

