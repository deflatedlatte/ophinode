import sys
if sys.version_info.major == 3 and sys.version_info.minor < 9:
    from typing import Mapping
else:
    from collections.abc import Mapping
import os.path
import collections
import multiprocessing
import multiprocessing.connection
import concurrent.futures
from typing import Any, Union, cast

from .page import Page
from .page_definition import PageDefinition
from .page_group import PageGroup
from .build_phase import BuildPhase
from .build_context import (
    build_page_group,
    load_build_result,
    raise_worker_error,
    PAGE_BUILD_STAGES,
    EXPORT_PATH_CHECK_STAGES,
    processor_stages_of,
    collect_processors,
    apply_published_changes,
    take_published_changes_of,
    exported_paths_of,
    _read_only_published_view,
    _lockstep_worker,
    _independent_worker,
    send_page_groups,
    _NO_DEFAULT,
    normalize_export_path,
    _own_export_data,
    write_files_to_directory,
)
from .config import (
    BUILD_CONTEXT_CONFIG_KEYS,
    ROOT_BUILD_CONTEXT_CONFIG_KEYS,
    DefaultConfig,
)
from ophinode.exceptions.site import (
    NoCurrentPageError,
    ExportPathCollisionError,
)
from ophinode.rendering.render_node import RenderNode

# e.g. "pre_prepare_site_build", "post_prepare_site_build", ...
SITE_BUILD_PROCESSOR_STAGES = processor_stages_of(
    ("prepare_site_build", "finalize_site_build")
)

def _describe_page_groups(subcontexts) -> str:
    names = ", ".join("'{}'".format(c.name) for c in subcontexts)
    if len(subcontexts) == 1:
        return "page group " + names
    return "one of page groups " + names

class RootBuildContext:
    def __init__(
        self,
        page_groups: dict,
        build_config: dict,
        processors: dict,
        site_data: dict,
        page_data: dict,
        misc_data: dict,
    ):
        self._build_phase = BuildPhase.INIT
        self._current_page_path = None
        self._current_page = None

        self._config: dict = {}
        if build_config is not None:
            self.update_config(build_config)

        self._page_groups = page_groups
        self._subcontexts: list = []
        self._page_build_results: dict = {}
        self._site_data = site_data
        self._page_data = page_data
        self._misc_data = misc_data
        # page group name -> page_group_data returned by its build (see
        # return_page_group_data_after_page_build)
        self._returned_page_group_data: dict = {}
        self._built_pages: dict = {}
        self._expanded_pages: dict = {}
        self._rendered_pages: dict = {}
        self._exported_files: dict = {}
        # export path -> page group name that exported it, or None if it
        # was exported by the RootBuildContext itself
        self._export_path_owners: dict = {}
        self._published_data: dict = {}

        self._processors = collect_processors(
            processors, SITE_BUILD_PROCESSOR_STAGES
        )

    def _run_processors(self, stage: str):
        for processor in self._processors[stage]:
            processor(self)

    def _run_preprocessors_for_prepare_site_build(self) -> "RootBuildContext":
        self._set_build_phase(BuildPhase.PRE_PREPARE_SITE_BUILD)
        self._run_processors("pre_prepare_site_build")
        return self

    def _prepare_site_build(self) -> "RootBuildContext":
        self._set_build_phase(BuildPhase.PREPARE_SITE_BUILD)
        # pages are prepared before subcontexts are created, so that
        # subcontexts start from the data prepared here (page group data
        # is copied into each subcontext when it is created)
        self._call_on_every_page("prepare_site")
        for page_group in self._page_groups.values():
            self.create_subcontext(page_group)
        return self

    def _call_on_every_page(self, method_name: str):
        for page_def in self.get_page_definitions():
            path, page = page_def.path, page_def.page
            self._set_current_page(path, page)
            try:
                getattr(page, method_name)(self)
            finally:
                self._unset_current_page()

    def _set_current_page(self, path, page):
        self._current_page_path = path
        self._current_page = page

    def _unset_current_page(self):
        self._current_page_path = None
        self._current_page = None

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

    def _run_postprocessors_for_prepare_site_build(self) -> "RootBuildContext":
        self._set_build_phase(BuildPhase.POST_PREPARE_SITE_BUILD)
        self._run_processors("post_prepare_site_build")
        return self

    def _run_preprocessors_for_finalize_site_build(self) -> "RootBuildContext":
        self._set_build_phase(BuildPhase.PRE_FINALIZE_SITE_BUILD)
        self._run_processors("pre_finalize_site_build")
        return self

    def _finalize_site_build(self):
        self._set_build_phase(BuildPhase.FINALIZE_SITE_BUILD)
        self._call_on_every_page("finalize_site")

    def write_exported_files(self, export_root_path: Union[str, None] = None):
        if export_root_path is None:
            export_root_path = self.get_config_value("export_root_path")
        write_files_to_directory(self._exported_files, export_root_path)

    def _run_postprocessors_for_finalize_site_build(self) -> "RootBuildContext":
        self._set_build_phase(BuildPhase.POST_FINALIZE_SITE_BUILD)
        self._run_processors("post_finalize_site_build")
        return self

    def _merge_data_from_build_results(self, build_result: dict):
        if "site_data" in build_result:
            self._site_data.update(build_result["site_data"])
        if "page_data" in build_result:
            self._page_data.update(build_result["page_data"])
        if "page_group_data" in build_result:
            # only the page group that returned it has this data, so it
            # is replaced as a whole rather than merged key by key
            self._returned_page_group_data[build_result["name"]] = (
                build_result["page_group_data"]
            )
        if "misc_data" in build_result:
            self._misc_data.update(build_result["misc_data"])
        if "built_pages" in build_result:
            self._built_pages.update(build_result["built_pages"])
        if "expanded_pages" in build_result:
            self._expanded_pages.update(build_result["expanded_pages"])
        if "rendered_pages" in build_result:
            self._rendered_pages.update(build_result["rendered_pages"])
        if "exported_files" in build_result:
            self._exported_files.update(build_result["exported_files"])

    @staticmethod
    def _describe_export_path_owner(owner):
        if owner is None:
            return "the site build"
        return "page group '{}'".format(owner)

    def _claim_export_paths(self, owner, paths):
        """Record that owner exported paths, or raise on a collision.

        owner is a page group name, or None for the RootBuildContext.
        Claiming the same path again for the same owner is allowed,
        because lockstep builds claim paths after the stages in
        EXPORT_PATH_CHECK_STAGES and again when page build results
        arrive.
        """
        owners = self._export_path_owners
        for path in paths:
            existing = owners.get(path, owner)
            if existing != owner:
                raise ExportPathCollisionError(
                    "{} and {} both exported '{}'".format(
                        self._describe_export_path_owner(existing),
                        self._describe_export_path_owner(owner),
                        path,
                    )
                )
        for path in paths:
            owners[path] = owner

    def _claim_exported_paths_by_page_group(self, exported_paths: dict):
        for page_group, paths in exported_paths.items():
            self._claim_export_paths(page_group, paths)

    def _record_page_build_result(self, result: dict):
        name = result["name"]
        # check before merging anything, so that a collision never
        # silently overwrites a file
        self._claim_export_paths(name, result.get("exported_paths", ()))
        self._page_build_results[name] = result
        if "published_data" in result:
            self._published_data[name] = dict(result["published_data"])
        if self.get_config_value("gather_and_merge_page_build_results"):
            self._merge_data_from_build_results(result)

    def _apply_published_changes(self, changes_by_page_group: dict):
        apply_published_changes(self._published_data, changes_by_page_group)

    def _build_independent_in_main_thread(self):
        for subcontext in self._subcontexts:
            self._record_page_build_result(build_page_group(subcontext))

    def _build_independent_with_processes(self):
        # Worker processes are managed here rather than by
        # multiprocessing.Pool, which waits forever when a worker dies
        # (e.g. killed for using too much memory) or sends a result that
        # cannot be loaded. Each worker is given a chunk of page groups,
        # and the next chunk when it sends the results back.
        subcontexts = self._subcontexts
        if not subcontexts:
            return
        chunksize = max(1, self.get_config_value("parallel_build_chunksize"))
        chunks = collections.deque(
            subcontexts[i:i + chunksize]
            for i in range(0, len(subcontexts), chunksize)
        )
        worker_count = min(self._parallel_worker_count(), len(chunks))

        mp_context = multiprocessing.get_context()
        workers = {}    # connection -> process
        finished_cleanly = False
        try:
            for _ in range(worker_count):
                parent_conn, child_conn = mp_context.Pipe()
                process = mp_context.Process(
                    target=_independent_worker,
                    args=(child_conn,),
                    daemon=True,
                )
                process.start()
                child_conn.close()
                workers[parent_conn] = process

            def worker_exited(conn):
                return RuntimeError(
                    "build worker process (pid {}) exited "
                    "unexpectedly".format(workers[conn].pid)
                )

            def give_next_chunk(conn):
                try:
                    send_page_groups(conn, chunks.popleft())
                except (BrokenPipeError, ConnectionResetError):
                    raise worker_exited(conn) from None
                busy.append(conn)

            busy: list = []
            for conn in workers:
                give_next_chunk(conn)
            while busy:
                # wait() returns the connections of busy that are ready,
                # but it is typed as returning any object it can wait on
                ready = cast(
                    "list[multiprocessing.connection.Connection]",
                    multiprocessing.connection.wait(busy),
                )
                for conn in ready:
                    try:
                        reply = conn.recv()
                    except EOFError:
                        raise worker_exited(conn) from None
                    busy.remove(conn)
                    if reply[0] == "error":
                        _, error, tb = reply
                        raise_worker_error(error, tb, "build worker process")
                    for page_group, data in reply[1]:
                        self._record_page_build_result(
                            load_build_result(page_group, data)
                        )
                    if chunks:
                        give_next_chunk(conn)

            for conn in workers:
                conn.send(None)
            finished_cleanly = True
        finally:
            if not finished_cleanly:
                # some workers may still be building
                for process in workers.values():
                    if process.is_alive():
                        process.terminate()
            for conn, process in workers.items():
                process.join()
                conn.close()

    def _build_independent_with_threads(self):
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=self._parallel_worker_count()
        ) as executor:
            for result in executor.map(build_page_group, self._subcontexts):
                self._record_page_build_result(result)

    def _build_lockstep_in_this_process(self, run_stage):
        """Run lockstep stages on subcontexts in this process.

        run_stage(stage) must run the stage on every subcontext, and
        return only after all of them are finished.
        """
        subcontexts = self._subcontexts
        for stage in PAGE_BUILD_STAGES:
            run_stage(stage)
            if stage in EXPORT_PATH_CHECK_STAGES:
                # detect collisions before any file is written
                self._claim_exported_paths_by_page_group(
                    exported_paths_of(subcontexts)
                )
            changes = take_published_changes_of(subcontexts)
            if changes:
                for subcontext in subcontexts:
                    subcontext._apply_published_changes(changes)
                self._apply_published_changes(changes)
        for subcontext in subcontexts:
            self._record_page_build_result(
                subcontext.complete_page_group_build()
            )

    def _build_lockstep_in_main_thread(self):
        def run_stage(stage):
            for subcontext in self._subcontexts:
                getattr(subcontext, stage)()
        self._build_lockstep_in_this_process(run_stage)

    def _build_lockstep_with_threads(self):
        # Threads share the same site_data, page_data and misc_data
        # objects, so page groups see each other's changes directly.
        # Waiting for every page group to finish a stage before starting
        # the next one makes the stages run in lockstep.
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=self._parallel_worker_count()
        ) as executor:
            def run_stage(stage):
                futures = [
                    executor.submit(getattr(subcontext, stage))
                    for subcontext in self._subcontexts
                ]
                concurrent.futures.wait(futures)
                for future in futures:
                    future.result()    # raise the first error, if any
            self._build_lockstep_in_this_process(run_stage)

    def _build_lockstep_with_processes(self):
        # Each worker process owns a fixed set of subcontexts for the
        # whole build. Between stages, only commands and published data
        # are exchanged, so the (growing) build state is never serialized
        # until the final result collection.
        subcontexts = self._subcontexts
        if not subcontexts:
            return
        worker_count = min(self._parallel_worker_count(), len(subcontexts))
        assignments = [subcontexts[i::worker_count] for i in range(worker_count)]

        mp_context = multiprocessing.get_context()
        workers = []
        finished_cleanly = False
        try:
            for assigned in assignments:
                parent_conn, child_conn = mp_context.Pipe()
                process = mp_context.Process(
                    target=_lockstep_worker,
                    args=(child_conn,),
                    daemon=True,
                )
                process.start()
                child_conn.close()
                workers.append((process, parent_conn))
                try:
                    send_page_groups(parent_conn, assigned)
                except (BrokenPipeError, ConnectionResetError):
                    raise RuntimeError(
                        "lockstep build worker (pid {}) exited "
                        "unexpectedly".format(process.pid)
                    ) from None

            def run_command(command):
                for _, conn in workers:
                    conn.send(command)
                # waiting for every worker acts as the barrier between
                # stages
                replies = []
                for (process, conn), assigned in zip(workers, assignments):
                    try:
                        reply = conn.recv()
                    except EOFError:
                        raise RuntimeError(
                            "lockstep build worker (pid {}) exited "
                            "unexpectedly during '{}'".format(
                                process.pid, command[:2]
                            )
                        ) from None
                    except Exception as exc:
                        # the worker pickled it, but it cannot be rebuilt
                        # here (e.g. an exception class whose __init__
                        # needs other arguments than the ones it keeps)
                        if command[0] == "stage":
                            what = "a value published during '{}' by".format(
                                command[1]
                            )
                        else:
                            what = "the build result of"
                        raise RuntimeError(
                            "{} {} could not be loaded in the main "
                            "process: {}: {}".format(
                                what,
                                _describe_page_groups(assigned),
                                type(exc).__name__,
                                exc,
                            )
                        ) from exc
                    if reply[0] == "error":
                        _, error, tb = reply
                        raise_worker_error(
                            error,
                            tb,
                            "lockstep build worker process during "
                            "'{}'".format(command[:2]),
                        )
                    replies.append(reply[1])
                return replies

            # changes published during a stage are sent to every worker
            # along with the command for the next stage
            pending_changes: dict = {}
            for stage in PAGE_BUILD_STAGES:
                command = ("stage", stage, pending_changes)
                pending_changes = {}
                for changes, exported_paths in run_command(command):
                    # page group names are unique, so workers never send
                    # changes for the same page group
                    pending_changes.update(changes)
                    if exported_paths is not None:
                        # sent after the stages in
                        # EXPORT_PATH_CHECK_STAGES, so collisions are
                        # detected before any file is written
                        self._claim_exported_paths_by_page_group(
                            exported_paths
                        )
                self._apply_published_changes(pending_changes)
            for results in run_command(("complete", pending_changes)):
                for result in results:
                    self._record_page_build_result(result)

            for process, conn in workers:
                conn.send(None)
            finished_cleanly = True
        finally:
            if not finished_cleanly:
                # some workers may still be waiting for a command
                for process, conn in workers:
                    if process.is_alive():
                        process.terminate()
            for process, conn in workers:
                process.join()
                conn.close()

    def _parallel_worker_count(self) -> int:
        workers = self.get_config_value("parallel_build_workers")
        if workers is None:
            workers = os.cpu_count() or 1
        return max(1, workers)

    def build_site(self) -> "RootBuildContext":
        # checked before anything runs, so that a typo or a bad
        # dependency is reported before prepare_site() is called on
        # every page
        build_strategy = self.get_config_value("build_strategy")
        if build_strategy not in ("independent", "lockstep"):
            raise ValueError("unknown build strategy: {}".format(build_strategy))
        enable_parallel_build = self.get_config_value("enable_parallel_build")
        backend = self.get_config_value("parallel_build_backend")
        if backend not in ("process", "thread"):
            raise ValueError(
                "unknown parallel build backend: {}".format(backend)
            )
        for page_group in self._page_groups.values():
            page_group.check_dependencies()

        self._run_preprocessors_for_prepare_site_build()
        self._prepare_site_build()
        self._run_postprocessors_for_prepare_site_build()

        if not enable_parallel_build:
            if build_strategy == "independent":
                self._build_independent_in_main_thread()
            else:
                self._build_lockstep_in_main_thread()
        elif backend == "process":
            if build_strategy == "independent":
                self._build_independent_with_processes()
            else:
                self._build_lockstep_with_processes()
        else:
            if build_strategy == "independent":
                self._build_independent_with_threads()
            else:
                self._build_lockstep_with_threads()

        self._run_preprocessors_for_finalize_site_build()
        self._finalize_site_build()
        self._run_postprocessors_for_finalize_site_build()

        if self.get_config_value("auto_write_exported_site_build_files"):
            self.write_exported_files()

        return self

    def create_subcontext(self, page_group: PageGroup):
        build_config = {}
        for k in BUILD_CONTEXT_CONFIG_KEYS:
            if k in self._config:
                build_config[k] = self._config[k]

        subcontext = page_group.create_build_context(
            build_config,
            self._site_data,
            self._page_data,
            self._misc_data,
        )
        self._subcontexts.append(subcontext)

    def get_config_value(self, key: str):
        if not isinstance(key, str):
            raise TypeError("key must be a str")
        if key not in ROOT_BUILD_CONTEXT_CONFIG_KEYS:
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
            if k not in ROOT_BUILD_CONTEXT_CONFIG_KEYS:
                if ignore_invalid_keys:
                    continue
                raise ValueError("unknown config key: {}".format(k))
            self._config[k] = v

    def get_build_phase(self) -> BuildPhase:
        return self._build_phase

    def _set_build_phase(self, phase: BuildPhase):
        if not isinstance(phase, BuildPhase):
            raise TypeError(
                "phase must be a BuildPhase, not {}".format(
                    phase.__class__.__name__
                )
            )
        self._build_phase = phase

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
        """Return the data of a page group.

        This is the data its page group build returned, if
        return_page_group_data_after_page_build and
        gather_and_merge_page_build_results are enabled and the build
        has finished. Otherwise, it is the data given to the Site or
        PageGroup (see BuildContext.page_group_data).
        """
        if page_group_name is None:
            page_group_name = "default"
        if not isinstance(page_group_name, str):
            raise TypeError("page group name must be a str")
        if page_group_name in self._returned_page_group_data:
            return self._returned_page_group_data[page_group_name]
        return self._page_groups[page_group_name].page_group_data

    def get_page_definition(
        self, page_path: Union[str, None] = None
    ) -> PageDefinition:
        """Return the PageDefinition of the page at page_path.

        If page_path is None, the current page is used (see
        current_page_path), and NoCurrentPageError is raised if there
        is none.
        """
        if page_path is None:
            if self._current_page_path is None:
                raise NoCurrentPageError(
                    "no page is currently being processed in this context"
                )
            page_path = self._current_page_path
        elif not isinstance(page_path, str):
            raise TypeError("path to a page must be a str")
        for page_group in self._page_groups.values():
            if page_path in page_group._pages_dict:
                return page_group._pages_dict[page_path]
        raise KeyError("no page at '{}'".format(page_path))

    def get_page(self, page_path: Union[str, None] = None) -> Page:
        """Return the Page at page_path (or the current Page if None)."""
        return self.get_page_definition(page_path).page

    def get_page_definitions(self) -> list:
        """Return PageDefinitions of all pages, grouped by page group."""
        definitions = []
        for page_group in self._page_groups.values():
            definitions.extend(page_group._pages)
        return definitions

    def get_pages(self) -> list:
        """Return all Pages, grouped by page group."""
        return [x.page for x in self.get_page_definitions()]

    def get_page_paths(self):
        return [x.path for x in self.get_page_definitions()]

    def has_page(self, page_path: str):
        if not isinstance(page_path, str):
            raise TypeError("path to a page must be a str")
        return any(
            page_path in page_group._pages_dict
            for page_group in self._page_groups.values()
        )

    def set_built_page(self, page_path: str, built_page: Any):
        self._built_pages[page_path] = built_page

    def get_built_page(self, page_path: str):
        return self._built_pages[page_path]

    def get_built_pages(self):
        return self._built_pages.copy()

    def get_built_page_paths(self):
        return list(self._built_pages.keys())

    def is_built_page_path(self, page_path: str):
        return page_path in self._built_pages

    def set_expanded_page(self, page_path: str, expanded_page: RenderNode):
        self._expanded_pages[page_path] = expanded_page

    def get_expanded_page(self, page_path: str):
        return self._expanded_pages[page_path]

    def get_expanded_pages(self):
        return self._expanded_pages.copy()

    def get_expanded_page_paths(self):
        return list(self._expanded_pages.keys())

    def is_expanded_page_path(self, page_path: str):
        return page_path in self._expanded_pages

    def set_rendered_page(self, page_path: str, rendered_page: str):
        self._rendered_pages[page_path] = rendered_page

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

        The file is written later, by write_exported_files() (which
        build_site() calls if auto_write_exported_site_build_files is
        enabled): a str as UTF-8; bytes, bytearray and memoryview as they
        are; any other value as JSON.
        """
        normalized_export_path = normalize_export_path(export_path)
        data = _own_export_data(data)
        if (
            normalized_export_path in self._exported_files
            or normalized_export_path in self._export_path_owners
        ):
            owner = self._export_path_owners.get(normalized_export_path)
            raise ExportPathCollisionError(
                "attempted to export a file to '{}', but {} already "
                "exported a file to that path".format(
                    normalized_export_path,
                    self._describe_export_path_owner(owner),
                )
            )
        self._claim_export_paths(None, (normalized_export_path,))
        self._exported_files[normalized_export_path] = data

    def get_exported_file(self, export_path: str):
        return self._exported_files[normalize_export_path(export_path)]

    def get_exported_files(self):
        return self._exported_files.copy()

    def get_exported_file_paths(self):
        return list(self._exported_files.keys())

    def is_exported_file_path(self, export_path: str):
        return normalize_export_path(export_path) in self._exported_files

    def get_published(
        self,
        key: str,
        page_group: str = "default",
        default: Any = _NO_DEFAULT,
    ):
        """Get a value published by a page group during the page build."""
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
    def published_data(self):
        """Read-only view of published data: {page group: {key: value}}."""
        return _read_only_published_view(self._published_data)

    def get_page_build_result(self, page_group_name: str) -> dict:
        return self._page_build_results[page_group_name]

