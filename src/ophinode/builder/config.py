import os

_cpu_count = os.cpu_count()

# These three groups are the single source of truth for the config keys
# of each class that has a config (Site, RootBuildContext, PageGroup and
# BuildContext): each class composes its keys from the groups that apply
# to it, instead of listing them all itself. The default value of every
# key is the method of DefaultConfig with the same name.

# Keys that decide how the whole site build is orchestrated (its strategy,
# its workers, and how page build results are merged and written). Only
# Site and RootBuildContext have them.
ORCHESTRATION_CONFIG_KEYS = {
    "build_strategy",
    "enable_parallel_build",
    "parallel_build_workers",
    "parallel_build_backend",
    "parallel_build_chunksize",
    "auto_write_exported_site_build_files",
    "gather_and_merge_page_build_results",
}

# Whether a Site or a PageGroup copies its definition for a build. It is
# read where that copy is made (Site.create_root_build_context() and
# PageGroup.create_build_context()), so build contexts do not have it.
PRESERVE_CONFIG_KEYS = {
    "preserve_site_definition_across_builds",
}

# Keys that control how pages are built, rendered and exported. Every
# class has them: a build passes them from the Site down to each
# BuildContext, where the values set on its PageGroup come first.
PAGE_BUILD_CONFIG_KEYS = {
    "export_root_path",
    "default_layout",
    "page_default_file_name",
    "auto_write_exported_page_build_files",
    "return_site_data_after_page_build",
    "return_page_data_after_page_build",
    "return_page_group_data_after_page_build",
    "return_misc_data_after_page_build",
    "return_built_pages_after_page_build",
    "return_expanded_pages_after_page_build",
    "return_rendered_pages_after_page_build",
    "return_exported_files_after_page_build",
    "html_default_escape_ampersands",
    "html_default_escape_tag_delimiters",
    "disable_auto_newline_when_rendering",
    "disable_auto_indent_when_rendering",
    "default_auto_indent_string",
    "append_newline_to_render_result",
}

SITE_CONFIG_KEYS = (
    ORCHESTRATION_CONFIG_KEYS | PRESERVE_CONFIG_KEYS | PAGE_BUILD_CONFIG_KEYS
)
ROOT_BUILD_CONTEXT_CONFIG_KEYS = (
    ORCHESTRATION_CONFIG_KEYS | PAGE_BUILD_CONFIG_KEYS
)
PAGE_GROUP_CONFIG_KEYS = PRESERVE_CONFIG_KEYS | PAGE_BUILD_CONFIG_KEYS
BUILD_CONTEXT_CONFIG_KEYS = set(PAGE_BUILD_CONFIG_KEYS)

class DefaultConfig:
    @staticmethod
    def export_root_path() -> str:
        """The root directory where exported files will be stored.

        Relevant Context:
            Site
        """
        return "./ophinode_exported_files"

    @staticmethod
    def default_layout():
        """Default Layout to be used for Pages, when no Layout is set.

        This is a Layout instance, or a factory that is called with the
        BuildContext and returns one. A factory is a function, or a
        Layout class whose constructor requires an argument; any other
        Layout class raises a TypeError, because it was most likely
        given without (). The same applies to Page.layout.

        Relevant Context:
            Site
        """
        return None

    @staticmethod
    def build_strategy():
        """How to build a Site.

        Allowed Values:
            "independent"
            "lockstep"

        Relevant Context:
            Site
        """
        return "independent"

    @staticmethod
    def enable_parallel_build():
        """Whether to enable parallel build or not.

        Relevant Context:
            Site
        """
        return False

    @staticmethod
    def parallel_build_workers():
        """How many workers to use when enable_parallel_build is enabled.

        If None, os.cpu_count() is used. With the "process" backend, no
        more worker processes are started than there is work for: with
        the "independent" build strategy, no more than there are chunks
        of PageGroups (see parallel_build_chunksize), and with the
        "lockstep" strategy, no more than there are PageGroups. With the
        "thread" backend, threads are started as they are needed, up to
        this number.

        Relevant Context:
            Site
        """
        return _cpu_count

    @staticmethod
    def parallel_build_chunksize():
        """How many PageGroups to give to each parallel worker at once.

        Each worker process receives batches containing this number
        (parallel_build_chunksize) of PageGroups, and receives the next
        batch when it has built them, so you can adjust this value to
        optimize build performance.

        Larger values are better when processing many small PageGroups
        because they reduce the overhead of dispatching the tasks to
        workers.

        Smaller values are better if you have larger but fewer
        PageGroups because PageGroups cannot be split between workers.

        This option only applies to the "independent" build strategy.
        With the "lockstep" strategy, PageGroups are distributed to
        workers in round-robin order when the build starts, and each
        worker keeps its PageGroups until the build is finished.

        Relevant Context:
            Site
        """
        return 1

    @staticmethod
    def parallel_build_backend():
        """What runs PageGroups in parallel, when parallel build is enabled.

        Allowed Values:
            "process"
                Worker processes. This gives true parallelism, but
                PageGroups (including their pages and processors) must be
                picklable. With the "lockstep" build strategy, page
                groups share data with each other only through
                BuildContext.publish(), and published values must be
                picklable. Changes to site_data, page_data, and misc_data
                are not visible to other page groups during the build.
            "thread"
                Worker threads. All PageGroups share the same site_data,
                page_data, misc_data, and published objects, so with the
                "lockstep" build strategy, page groups see each other's
                changes after every build stage, without any restriction
                on what objects can be shared. Code running in page
                builds must be thread-safe. On Python builds with the GIL,
                threads do not run Python code in parallel, so this is
                only faster on free-threaded Python builds.

        Relevant Context:
            Site
        """
        return "process"

    @staticmethod
    def preserve_site_definition_across_builds():
        """Try to preserve site definition before and after each build.

        When this option is enabled, Sites and PageGroups will deepcopy
        its data when creating RootBuildContexts and BuildContexts. This
        is meant to protect Sites and PageGroups from being altered
        during builds, but the protection is not perfect and can be
        easily bypassed.

        When this option is disabled, the data is only shallow-copied to
        keep builds fast, so it is shared by reference: changes made to
        nested objects during a build may be visible to the Site and,
        without worker processes (i.e. when parallel build is disabled
        or the "thread" backend is used), to other PageGroups. With the
        "process" backend, each worker has its own copy instead, so do
        not rely on either behavior. Use BuildContext.publish() to share
        data between PageGroups.

        It is advised to restart Python and reinstantiate Sites rather
        than relying on this option for consecutive rebuilds, unless
        there is a reason not to.

        Relevant Context:
            Site
            PageGroup
        """
        return False

    @staticmethod
    def page_default_file_name():
        """Default file name for pages.

        This is used as the file name of a page when its page path ends
        with '/'. Note that this option might be ignored if
        Page.export_page() is overridden, because its value is used in
        the default implementation of export_page().

        Relevant Context:
            Site
            PageGroup
        """
        return "index.html"

    @staticmethod
    def auto_write_exported_page_build_files():
        """Automatically write exported files after the page build.

        When enabled, each BuildContext writes its exported files to the
        file system after completing its page build. Because the files
        are written by individual BuildContexts rather than the
        RootBuildContext, they can be written in parallel if
        enable_parallel_build is enabled. This can improve build
        performance when there is no need to synchronize the build
        results in the RootBuildContext.

        While it is technically possible to enable this option and
        auto_write_exported_site_build_files at the same time, care must
        be taken to avoid writing the same exported files twice.

        Files exported to the same path by different PageGroups are
        reported with ExportPathCollisionError. With the "lockstep"
        build strategy, this happens before any PageGroup writes its
        files. With the "independent" strategy, PageGroups do not wait
        for each other, so the collision is only found after the
        PageGroups have written their files: the file written last is
        kept, and the build fails.

        Relevant Context:
            Site
            PageGroup
        """
        return False

    @staticmethod
    def auto_write_exported_site_build_files():
        """Automatically write exported files after the site build.

        When enabled, the RootBuildContext writes its exported files to
        the file system after completing the site build. If this option
        is disabled, you have to manually call write_exported_files()
        after the build.

        Relevant Context:
            Site
        """
        return True

    @staticmethod
    def return_site_data_after_page_build() -> bool:
        """Return site_data to RootBuildContext after the page build.

        When enabled, the BuildContext returns its site_data to the
        parent RootBuildContext after completing the page group build.

        When page build results are merged (see
        gather_and_merge_page_build_results), the returned site_data is
        merged one top-level key at a time: if several page groups
        return the same key, the value of the page group merged last
        replaces the others.

        With worker processes, each page group works on its own copy,
        and returns only the top-level keys it added or changed (a
        change inside a nested object counts as a change of its key),
        so a key that a page group did not change never replaces what
        other page groups changed. Page groups that change different
        parts of the same nested object (e.g. add different entries to
        the same dict) still both return that key, and only one page
        group's version is kept. To combine values from several page
        groups, use BuildContext.publish().

        Relevant Context:
            PageGroup
        """
        return False

    @staticmethod
    def return_page_data_after_page_build():
        """Return page_data to RootBuildContext after the page build.

        When enabled, the BuildContext returns its page_data to the
        parent RootBuildContext after completing the page group build.

        Only the data of the page group's own pages is returned, so page
        groups never overwrite each other's page data when it is merged.

        Relevant Context:
            PageGroup
        """
        return False

    @staticmethod
    def return_page_group_data_after_page_build():
        """Return page_group_data to RootBuildContext after the page build.

        When enabled, the BuildContext returns its page_group_data to
        the parent RootBuildContext after completing the page group
        build. When page build results are merged (see
        gather_and_merge_page_build_results), it replaces what
        RootBuildContext.get_page_group_data() returns for this page
        group. The data given to the Site or PageGroup is not changed,
        so the next build starts from it again.

        Relevant Context:
            PageGroup
        """
        return False

    @staticmethod
    def return_misc_data_after_page_build():
        """Return misc_data to RootBuildContext after the page build.

        When enabled, the BuildContext returns its misc_data to the
        parent RootBuildContext after completing the page group build.

        When page build results are merged (see
        gather_and_merge_page_build_results), the returned misc_data is
        merged one top-level key at a time: if several page groups
        return the same key, the value of the page group merged last
        replaces the others.

        With worker processes, each page group works on its own copy,
        and returns only the top-level keys it added or changed (a
        change inside a nested object counts as a change of its key),
        so a key that a page group did not change never replaces what
        other page groups changed. Page groups that change different
        parts of the same nested object (e.g. add different entries to
        the same dict) still both return that key, and only one page
        group's version is kept. To combine values from several page
        groups, use BuildContext.publish().

        Relevant Context:
            PageGroup
        """
        return True

    @staticmethod
    def return_built_pages_after_page_build():
        """Return built pages to RootBuildContext after the page build.

        When enabled, the BuildContext returns its built pages to the
        parent RootBuildContext after completing the page group build.

        Relevant Context:
            PageGroup
        """
        return False

    @staticmethod
    def return_expanded_pages_after_page_build():
        """Return expanded pages to RootBuildContext after the page build.

        When enabled, the BuildContext returns its expanded pages to the
        parent RootBuildContext after completing the page group build.

        Relevant Context:
            PageGroup
        """
        return False

    @staticmethod
    def return_rendered_pages_after_page_build():
        """Return rendered pages to RootBuildContext after the page build.

        When enabled, the BuildContext returns its rendered pages to the
        parent RootBuildContext after completing the page group build.

        Relevant Context:
            PageGroup
        """
        return False

    @staticmethod
    def return_exported_files_after_page_build():
        """Return exported files to RootBuildContext after the page build.

        When enabled, the BuildContext returns its exported files to the
        parent RootBuildContext after completing the page group build.

        When disabled, auto_write_exported_site_build_files does not
        write the files exported by this page group, so they are only
        written if auto_write_exported_page_build_files is enabled.

        Relevant Context:
            PageGroup
        """
        return True

    @staticmethod
    def gather_and_merge_page_build_results():
        """Gather and merge data returned by page builds.

        When enabled, the RootBuildContext gathers data returned by
        individual BuildContexts after each page build and merges it
        into its site_data, page_data, page group data, misc_data,
        built_pages, expanded_pages, rendered_pages, and exported_files.

        Merging is done key by key in the order page builds finish, so
        when page groups return the same top-level key of site_data or
        misc_data, the last one wins (see
        return_site_data_after_page_build).

        When disabled, auto_write_exported_site_build_files does not
        write files exported by page groups (only files exported by the
        RootBuildContext itself), so they are only written if
        auto_write_exported_page_build_files is enabled.

        Relevant Context:
            Site
        """
        return True

    @staticmethod
    def html_default_escape_ampersands():
        """Escape ampersands (&) in HTML text nodes by default.

        When enabled, all ampersands (&) in text nodes and attribute
        values of ophinode.nodes.html are escaped as "&amp;", so text is
        shown exactly as given (e.g. "&copy;" is shown as is, not as a
        copyright sign). The contents of script and style elements are
        never escaped by default, because browsers do not decode
        character references in them.

        Disable this to write character references (e.g. "&nbsp;") in
        strings. A single element can also opt out with
        escape_ampersands=False (or escape_ampersands(False)): this
        applies to all of its text, however it is given (directly, in
        lists, from callables, ...), but not to nested elements, which
        use their own settings.

        Relevant Context:
            Site
        """
        return True

    @staticmethod
    def html_default_escape_tag_delimiters():
        """Escape tag delimiters (< and >) in HTML text nodes by default.

        When enabled, all tag delimiters (< and >) in text nodes of
        ophinode.nodes.html are escaped as "&lt;" and "&gt;".

        Relevant Context:
            Site
        """
        return True

    @staticmethod
    def disable_auto_newline_when_rendering():
        """Disable automatic newline insertion between render nodes.

        When enabled, newlines are not automatically inserted between
        render nodes.

        Relevant Context:
            Site
        """
        return False

    @staticmethod
    def disable_auto_indent_when_rendering():
        """Disable automatic indentation of render nodes.

        When enabled, the text output of render nodes is not
        automatically indented.

        Relevant Context:
            Site
        """
        return False

    @staticmethod
    def default_auto_indent_string():
        """Default string used for automatic indentation.

        Relevant Context:
            Site
        """
        return "  "

    @staticmethod
    def append_newline_to_render_result():
        """Whether to append an extra newline to the rendered output.

        Relevant Context:
            Site
        """
        return False
