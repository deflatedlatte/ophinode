import sys
import copy
from typing import Any, Union
if sys.version_info.major == 3 and sys.version_info.minor < 9:
    from typing import Callable, Mapping
else:
    from collections.abc import Callable, Mapping

from .build_context import (
    BuildContext,
    DEPENDENCY_STAGES,
    PAGE_BUILD_PROCESSOR_STAGES,
    resolve_page_order,
)
from .config import (
    PAGE_GROUP_CONFIG_KEYS,
    BUILD_CONTEXT_CONFIG_KEYS,
    DefaultConfig,
)

class PageGroup:
    def __init__(self, name):
        self._name = name
        self._config = {}
        self._pages_dict = {}
        self._pages = []
        # stage -> [(source dependency group, target dependency group)]
        self._dependencies = {}
        self._page_group_data = {}

        # stage -> [processor, ...]
        self._processors: dict = {
            stage: [] for stage in PAGE_BUILD_PROCESSOR_STAGES
        }

    @property
    def name(self):
        return self._name

    @property
    def page_group_data(self):
        return self._page_group_data

    def check_dependencies(self):
        """Raise if the dependencies of this page group cannot be resolved.

        Raises UnknownDependencyGroupError or DependencyCycleError. The
        build of the page group resolves them again on its own copy of
        the pages, but checking them here lets a site build report them
        before anything runs.
        """
        resolve_page_order(self._name, self._pages, self._dependencies)

    def create_build_context(
        self,
        build_config,
        site_data,
        page_data,
        misc_data,
    ):
        cfg = {}
        for k in BUILD_CONTEXT_CONFIG_KEYS:
            if k in self._config:
                cfg[k] = self._config[k]
            elif k in build_config:
                cfg[k] = build_config[k]
            else:
                cfg[k] = self.get_config_value(k)

        if self.get_config_value("preserve_site_definition_across_builds"):
            cfg_to_pass = copy.deepcopy(cfg)
            pages = copy.deepcopy(self._pages)
            dependencies = copy.deepcopy(self._dependencies)
            processors = copy.deepcopy(self._processors)
        else:
            cfg_to_pass = cfg
            pages = self._pages.copy()
            dependencies = {
                stage: list(edges)
                for stage, edges in self._dependencies.items()
            }
            processors = {
                stage: list(stage_processors)
                for stage, stage_processors in self._processors.items()
            }

        return BuildContext(
            self._name,
            pages,
            dependencies,
            site_data,
            page_data,
            misc_data,
            self._page_group_data.copy(),
            cfg_to_pass,
            processors,
        )

    def get_config_value(self, key: str):
        if not isinstance(key, str):
            raise TypeError(
                "key must be a str, not {}".format(key.__class__.__name__)
            )
        if key not in PAGE_GROUP_CONFIG_KEYS:
            raise ValueError("unknown config key: {}".format(key))
        if key in self._config:
            return self._config[key]
        return getattr(DefaultConfig, key)()

    def set_config_value(self, key: str, value: Any):
        if not isinstance(key, str):
            raise TypeError(
                "key must be a str, not {}".format(key.__class__.__name__)
            )
        if key not in PAGE_GROUP_CONFIG_KEYS:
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
            if k not in PAGE_GROUP_CONFIG_KEYS:
                if ignore_invalid_keys:
                    continue
                raise ValueError("unknown config key: {}".format(k))
            self._config[k] = v

    def add_page(self, page_definition):
        self._pages_dict[page_definition.path] = page_definition
        self._pages.append(page_definition)

    def add_dependency(
        self,
        source: str,
        target: str,
        stage: Union[str, None] = None,
    ):
        """Make dependency group source depend on dependency group target.

        In each affected stage, pages of target are processed before
        pages of source. If stage is None, the dependency applies to
        every stage that processes pages one by one (see
        DEPENDENCY_STAGES). Both dependency groups must belong to this
        page group, which is checked when the build starts.
        """
        if not isinstance(source, str) or not isinstance(target, str):
            raise TypeError("dependency group names must be str")
        if source == target:
            raise ValueError(
                "dependency group '{}' cannot depend on itself".format(source)
            )
        if stage is None:
            stages: tuple = DEPENDENCY_STAGES
        elif stage in DEPENDENCY_STAGES:
            stages = (stage,)
        else:
            raise ValueError(
                "invalid stage for a dependency: '{}' (expected one of {} "
                "or None)".format(stage, ", ".join(DEPENDENCY_STAGES))
            )
        for s in stages:
            self._dependencies.setdefault(s, []).append((source, target))

    def add_processor(
        self,
        stage: str,
        processor: Callable[["BuildContext"], None],
    ):
        if not isinstance(stage, str):
            raise ValueError("processor stage must be a str")
        if not callable(processor):
            raise TypeError("processor must be a callable")

        if stage not in self._processors:
            raise ValueError("invalid processor stage: '{}'".format(stage))
        self._processors[stage].append(processor)
