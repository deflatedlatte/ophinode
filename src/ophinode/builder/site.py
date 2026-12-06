import sys
import copy
from typing import Any, Union
if sys.version_info.major == 3 and sys.version_info.minor < 9:
    from typing import Iterable, Callable, Mapping, Sequence
else:
    from collections.abc import Iterable, Callable, Mapping, Sequence

from .page import Page
from .page_group import PageGroup
from .page_definition import PageDefinition
from .build_context import PAGE_BUILD_PROCESSOR_STAGES
from .root_build_context import (
    RootBuildContext,
    SITE_BUILD_PROCESSOR_STAGES,
)
from .config import (
    SITE_CONFIG_KEYS,
    ROOT_BUILD_CONTEXT_CONFIG_KEYS,
    DefaultConfig,
)

# A processor gets the BuildContext of its page group in page build
# stages (e.g. "pre_build_pages"), and the RootBuildContext in site build
# stages (e.g. "post_prepare_site_build"). This type does not tie the
# context to the stage, so the context is Any here.
Processor = Callable[[Any], None]

# processors as given to Site() and the render functions: (stage,
# processor), (stage, processor, page group) or a mapping with the keys
# "stage", "processor" and optionally "page_group"; and pages as given to
# Site(): (path, page), (path, page, page group), (path, page, page group,
# dependency group) or a mapping with the keys "path", "page" and
# optionally "page_group" and "dependency_group".
#
# tuple cannot be subscripted before Python 3.9, so typing.Tuple is used
# there, like the typing imports above; it is deprecated since 3.9, where
# tuple is used instead. This check is written with a tuple, unlike the
# one above, because type checkers only understand this form, so they see
# the branch for the Python version they check for.
if sys.version_info < (3, 9):
    from typing import Tuple

    ProcessorSpecs = Union[
        Iterable[
            Union[
                Mapping,
                Tuple[str, Processor],
                Tuple[str, Processor, Union[str, None]],
            ]
        ],
        None
    ]
    PageSpecs = Union[
        Iterable[
            Union[
                Mapping,
                Tuple[str, Page],
                Tuple[str, Page, Union[str, None]],
                Tuple[str, Page, Union[str, None], Union[str, None]],
            ]
        ],
        None
    ]
else:
    ProcessorSpecs = Union[
        Iterable[
            Union[
                Mapping,
                tuple[str, Processor],
                tuple[str, Processor, Union[str, None]],
            ]
        ],
        None
    ]
    PageSpecs = Union[
        Iterable[
            Union[
                Mapping,
                tuple[str, Page],
                tuple[str, Page, Union[str, None]],
                tuple[str, Page, Union[str, None], Union[str, None]],
            ]
        ],
        None
    ]

class Site:
    def __init__(
        self,
        config: Union[Mapping, None] = None,
        pages: PageSpecs = None,
        processors: ProcessorSpecs = None,
        site_data: Union[Mapping[str, Any], None] = None,
        page_data: Union[Mapping[str, Mapping[str, Any]], None] = None,
        page_group_data: Union[Mapping[str, Mapping[str, Any]], None] = None,
        misc_data: Union[Mapping[str, Any], None] = None,
    ):
        self._config: dict = {}
        if config is not None:
            self.update_config(config)

        self._pages_dict: dict = {}
        self._pages: list = []
        self._page_groups: dict = {}
        self._page_data: dict = {}
        if pages is not None:
            if not isinstance(pages, Iterable):
                raise TypeError("pages must be an iterable")
            for page_spec in pages:
                if isinstance(
                    page_spec, (str, bytes, bytearray, memoryview)
                ):
                    raise TypeError(
                        "object of type {} cannot be given as a page "
                        "specification".format(page_spec.__class__.__name__)
                    )
                elif isinstance(page_spec, Mapping):
                    if "path" not in page_spec:
                        raise ValueError(
                            "page specification does not contain 'path'"
                        )
                    if "page" not in page_spec:
                        raise ValueError(
                            "page specification does not contain 'page'"
                        )
                    path = page_spec["path"]
                    page = page_spec["page"]
                    page_group = None
                    dependency_group = None
                    if "page_group" in page_spec:
                        page_group = page_spec["page_group"]
                    if "dependency_group" in page_spec:
                        dependency_group = page_spec["dependency_group"]
                elif isinstance(page_spec, Sequence):
                    if len(page_spec) == 2:
                        path, page = page_spec
                        page_group, dependency_group = None, None
                    elif len(page_spec) == 3:
                        path, page, page_group = page_spec
                        dependency_group = None
                    elif len(page_spec) == 4:
                        path, page, page_group, dependency_group = (
                            page_spec
                        )
                    else:
                        raise ValueError(
                            "page specification contains wrong number of "
                            "arguments (expected 2~4, but {} given)".format(
                                len(page_spec)
                            )
                        )
                else:
                    raise TypeError(
                        "object of type {} cannot be given as a page "
                        "specification".format(page_spec.__class__.__name__)
                    )
                self.add_page(path, page, page_group, dependency_group)

        # stage -> [processor, ...], for site build stages only; page
        # build processors are kept by page groups
        self._processors: dict = {
            stage: [] for stage in SITE_BUILD_PROCESSOR_STAGES
        }
        if processors is not None:
            if not isinstance(processors, Iterable):
                raise TypeError("processors must be an iterable")
            for processor_spec in processors:
                if isinstance(
                    processor_spec, (str, bytes, bytearray, memoryview)
                ):
                    raise TypeError(
                        "object of type {} cannot be given as a processor "
                        "specification".format(
                            processor_spec.__class__.__name__
                        )
                    )
                elif isinstance(processor_spec, Mapping):
                    if "stage" not in processor_spec:
                        raise ValueError(
                            "processor specification does not contain 'stage'"
                        )
                    if "processor" not in processor_spec:
                        raise ValueError(
                            "processor specification does not contain "
                            "'processor'"
                        )
                    stage = processor_spec["stage"]
                    processor = processor_spec["processor"]
                    page_group = None
                    if "page_group" in processor_spec:
                        page_group = processor_spec["page_group"]
                elif isinstance(processor_spec, Sequence):
                    if len(processor_spec) == 2:
                        stage, processor = processor_spec
                        page_group = None
                    elif len(processor_spec) == 3:
                        stage, processor, page_group = processor_spec
                    else:
                        raise ValueError(
                            "processor specification contains wrong number of"
                            " arguments (expected 2~3, but {} given)".format(
                                len(processor_spec)
                            )
                        )
                else:
                    raise TypeError(
                        "object of type {} cannot be given as a processor "
                        "specification".format(
                            processor_spec.__class__.__name__
                        )
                    )
                self.add_processor(stage, processor, page_group)

        self._site_data = {}
        self._misc_data = {}
        if site_data is not None:
            for k, v in site_data.items():
                self._site_data[k] = v
        if page_data is not None:
            for k, v in page_data.items():
                if k not in self._page_data:
                    raise ValueError(
                        "page data provided for a non-existent page: "
                        "{}".format(k)
                    )
                pd = self._page_data[k]
                for k2, v2 in v.items():
                    pd[k2] = v2
        if page_group_data is not None:
            for k, v in page_group_data.items():
                if k not in self._page_groups:
                    raise ValueError(
                        "page group data provided for a non-existent page "
                        "group: {}".format(k)
                    )
                pgrp = self._page_groups[k]
                pgrp_d = pgrp.page_group_data
                for k2, v2 in v.items():
                    pgrp_d[k2] = v2
        if misc_data is not None:
            for k, v in misc_data.items():
                self._misc_data[k] = v

    def get_config_value(self, key: str):
        if not isinstance(key, str):
            raise TypeError(
                "key must be a str, not {}".format(key.__class__.__name__)
            )
        if key not in SITE_CONFIG_KEYS:
            raise ValueError("unknown config key: {}".format(key))
        if key in self._config:
            return self._config[key]
        return getattr(DefaultConfig, key)()

    def set_config_value(self, key: str, value: Any):
        if not isinstance(key, str):
            raise TypeError(
                "key must be a str, not {}".format(key.__class__.__name__)
            )
        if key not in SITE_CONFIG_KEYS:
            raise ValueError("unknown config key: {}".format(key))
        self._config[key] = value

    def update_config(
        self,
        config_values: Mapping,
        ignore_invalid_keys: bool = False
    ):
        if not isinstance(config_values, Mapping):
            raise TypeError("config_values must be a mapping")
        for k, v in config_values.items():
            if k not in SITE_CONFIG_KEYS:
                if ignore_invalid_keys:
                    continue
                raise ValueError("unknown config key: {}".format(k))
            self._config[k] = v

    def get_page_group(self, page_group: str):
        if not isinstance(page_group, str):
            raise TypeError(
                "page_group must be a str, not {}".format(
                    page_group.__class__.__name__
                )
            )
        return self._page_groups[page_group]

    def add_page(
        self,
        path: str,
        page: Page,
        page_group: Union[str, None] = None,
        dependency_group: Union[str, None] = None,
    ):
        if not isinstance(path, str):
            raise TypeError(
                "path to a page must be a str, not {}".format(
                    path.__class__.__name__
                )
            )
        if not isinstance(page, Page):
            raise TypeError(
                "page must be an instance of Page, not {}".format(
                    page.__class__.__name__
                )
            )
        if path in self._pages_dict:
            raise ValueError("duplicate page path: " + path)

        if page_group is None:
            page_group = "default"
        if not isinstance(page_group, str):
            raise TypeError(
                "page_group must be a str or None, not {}".format(
                    page_group.__class__.__name__
                )
            )

        if dependency_group is None:
            dependency_group = path
        if not isinstance(dependency_group, str):
            raise TypeError(
                "dependency_group must be a str or None, not {}".format(
                    dependency_group.__class__.__name__
                )
            )

        if page_group not in self._page_groups:
            self._page_groups[page_group] = PageGroup(page_group)
        page_group_instance = self._page_groups[page_group]

        page_definition = PageDefinition(
            path, page, page_group, dependency_group
        )
        page_group_instance.add_page(page_definition)

        self._pages_dict[path] = page_definition
        self._pages.append(page_definition)
        self._page_data[path] = {}

        return page_definition

    def get_page_definition(self, path: str) -> PageDefinition:
        """Return the PageDefinition of the page at path."""
        if not isinstance(path, str):
            raise TypeError("path to a page must be a str")
        if path not in self._pages_dict:
            raise KeyError("no page at '{}'".format(path))
        return self._pages_dict[path]

    def get_page(self, path: str) -> Page:
        """Return the Page at path."""
        return self.get_page_definition(path).page

    def get_page_definitions(self) -> list:
        """Return PageDefinitions of all pages, in the order they were added."""
        return self._pages.copy()

    def get_pages(self) -> list:
        """Return all Pages, in the order they were added."""
        return [x.page for x in self._pages]

    def get_page_paths(self):
        return [x.path for x in self._pages]

    def has_page(self, path: str):
        if not isinstance(path, str):
            raise TypeError("path to a page must be a str")
        return path in self._pages_dict

    def add_dependency(
        self,
        source: str,
        target: str,
        page_group: Union[str, None] = None,
        stage: Union[str, None] = None,
    ):
        """Make dependency group source depend on dependency group target.

        Pages of target are processed before pages of source in each
        affected page build stage, so pages of source can use results of
        pages of target in the same stage (e.g. built pages or page
        data). A page's dependency group is its path unless another one
        is given to add_page().

        Dependency groups are scoped to a page group (page_group, or
        "default" if None), because page groups may be built in
        different processes. If stage is None, the dependency applies
        to every page build stage that processes pages one by one.
        """
        if page_group is None:
            page_group = "default"
        if not isinstance(page_group, str):
            raise TypeError("page_group must be a str or None")
        if page_group not in self._page_groups:
            self._page_groups[page_group] = PageGroup(page_group)
        self._page_groups[page_group].add_dependency(source, target, stage)

    def add_processor(
        self,
        stage: str,
        processor: Processor,
        page_group: Union[str, None] = None,
    ):
        if not isinstance(stage, str):
            raise ValueError("processor stage must be a str")
        if not callable(processor):
            raise TypeError("processor must be a callable")
        if page_group is not None and not isinstance(page_group, str):
            raise ValueError("page_group must be a str or None")

        if stage in SITE_BUILD_PROCESSOR_STAGES:
            if page_group is not None:
                raise ValueError(
                    "preprocessors and postprocessors for site build can "
                    "only have 'page_group' set to None"
                )
            self._processors[stage].append(processor)
        elif stage in PAGE_BUILD_PROCESSOR_STAGES:
            if page_group is None:
                page_group = "default"
            if page_group not in self._page_groups:
                self._page_groups[page_group] = PageGroup(page_group)
            self._page_groups[page_group].add_processor(stage, processor)
        else:
            raise ValueError("invalid processor stage: '{}'".format(stage))

    @property
    def site_data(self):
        return self._site_data

    @property
    def misc_data(self):
        return self._misc_data

    def get_site_data(self):
        return self._site_data

    def get_page_data(self, page_path: str):
        if not isinstance(page_path, str):
            raise TypeError("path to a page must be a str")
        return self._page_data[page_path]

    def get_misc_data(self):
        return self._misc_data

    def get_page_group_data(self, page_group_name: Union[str, None] = None):
        if page_group_name is None:
            page_group_name = "default"
        if not isinstance(page_group_name, str):
            raise TypeError("page group name must be a str")
        return self._page_groups[page_group_name].page_group_data

    def create_root_build_context(self) -> RootBuildContext:
        build_config = {}
        for k in ROOT_BUILD_CONTEXT_CONFIG_KEYS:
            if k in self._config:
                build_config[k] = self._config[k]

        if self.get_config_value("preserve_site_definition_across_builds"):
            build_config_to_pass = copy.deepcopy(build_config)
            page_groups = copy.deepcopy(self._page_groups)
            processors = copy.deepcopy(self._processors)
            site_data = copy.deepcopy(self._site_data)
            page_data = copy.deepcopy(self._page_data)
            misc_data = copy.deepcopy(self._misc_data)
        else:
            build_config_to_pass = build_config
            page_groups = self._page_groups.copy()
            processors = {
                stage: list(stage_processors)
                for stage, stage_processors in self._processors.items()
            }
            site_data = self._site_data.copy()
            page_data = self._page_data.copy()
            misc_data = self._misc_data.copy()

        return RootBuildContext(
            page_groups,
            build_config_to_pass,
            processors,
            site_data,
            page_data,
            misc_data,
        )

    def build_site(self) -> RootBuildContext:
        context = self.create_root_build_context()
        return context.build_site()

