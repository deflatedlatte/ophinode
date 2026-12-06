"""Errors raised in worker processes reach the main process."""
import faulthandler
import os
import threading
import unittest

from ophinode import Layout, Page, Site
from ophinode.exceptions.site import WorkerExceptionError

class TextLayout(Layout):
    def build(self, page, context):
        return "x"

class NeedsTwoArguments(Exception):
    """Pickles, but cannot be rebuilt from the arguments it keeps."""
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code

class HoldsALock(Exception):
    """Cannot be pickled at all."""
    def __init__(self, message):
        super().__init__(message)
        self.lock = threading.Lock()

class Plain(Exception):
    pass

class FailingPage(Page):
    def __init__(self, kind):
        self.kind = kind

    def prepare_page(self, context):
        if self.kind == "publish lock":
            # nothing is raised here: the value fails when the worker
            # sends it to the main process at the end of the stage
            context.publish("unsendable", threading.Lock())
            return
        if self.kind == "publish two arguments":
            # pickles in the worker, but cannot be loaded in the main
            # process
            context.publish("unloadable", NeedsTwoArguments("boom", 2))
            return
        if self.kind == "misc two arguments":
            # misc_data is returned with the build result by default
            context.misc_data["unloadable"] = NeedsTwoArguments("boom", 2)
            return
        if self.kind == "exit":
            # like a worker killed by the system (e.g. out of memory);
            # only ever runs in a worker process, see build()
            os._exit(1)
        if self.kind == "two arguments":
            raise NeedsTwoArguments("boom", 2)
        if self.kind == "lock":
            raise HoldsALock("boom")
        raise Plain("boom")

def build(kind, strategy):
    Site(
        {
            "default_layout": TextLayout(),
            "auto_write_exported_site_build_files": False,
            "build_strategy": strategy,
            "enable_parallel_build": True,
            "parallel_build_backend": "process",
            "parallel_build_workers": 2,
        },
        [("/a", FailingPage(kind)), ("/b", Page(), "other")],
    ).build_site()

class WorkerErrorTest(unittest.TestCase):
    def build_and_catch(self, kind, strategy):
        """Return the exception raised by the build.

        A build that hangs would hang the test run, so faulthandler ends
        the process with a traceback instead (a Python watchdog thread
        would make forking the workers unsafe).
        """
        faulthandler.dump_traceback_later(120, exit=True)
        try:
            build(kind, strategy)
        except BaseException as exc:
            return exc
        finally:
            faulthandler.cancel_dump_traceback_later()
        self.fail("the build raised no exception")

    def test_exceptions_that_cannot_be_sent_are_replaced(self):
        for strategy in ("independent", "lockstep"):
            for kind, name in (
                ("two arguments", "NeedsTwoArguments"),
                ("lock", "HoldsALock"),
            ):
                with self.subTest(strategy=strategy, kind=kind):
                    exc = self.build_and_catch(kind, strategy)
                    self.assertIsInstance(exc, WorkerExceptionError)
                    self.assertIn(name + ": boom", str(exc))
                    # the traceback from the worker is kept as the cause
                    self.assertIn("prepare_page", str(exc.__cause__))

    def test_other_exceptions_keep_their_type(self):
        for strategy in ("independent", "lockstep"):
            with self.subTest(strategy=strategy):
                exc = self.build_and_catch("plain", strategy)
                self.assertIsInstance(exc, Plain)
                self.assertIn("prepare_page", str(exc.__cause__))

    def test_published_value_that_cannot_be_sent_is_named(self):
        # "lockstep" sends published values to other workers after each
        # stage, and "independent" sends them with the build result
        for strategy, destination, sender in (
            ("lockstep", "other worker processes", "_send_published_changes"),
            ("independent", "the main process", "_pickle_build_result"),
        ):
            with self.subTest(strategy=strategy):
                exc = self.build_and_catch("publish lock", strategy)
                self.assertIsInstance(exc, TypeError)
                self.assertIn(
                    "value published as 'unsendable' by page group "
                    "'default' cannot be sent to " + destination,
                    str(exc),
                )
                # the traceback from the worker is kept as the cause
                self.assertIn(sender, str(exc.__cause__))

    def test_worker_that_exits_is_reported(self):
        for strategy in ("independent", "lockstep"):
            with self.subTest(strategy=strategy):
                exc = self.build_and_catch("exit", strategy)
                self.assertIsInstance(exc, RuntimeError)
                self.assertIn("exited unexpectedly", str(exc))

    def test_result_that_cannot_be_loaded_is_reported(self):
        exc = self.build_and_catch("publish two arguments", "independent")
        self.assertIsInstance(exc, RuntimeError)
        self.assertIn(
            "build result of page group 'default' was sent by its worker "
            "process, but could not be loaded in the main process",
            str(exc),
        )
        # with "lockstep", the main process loads the published value
        # after the stage it was published in
        exc = self.build_and_catch("publish two arguments", "lockstep")
        self.assertIsInstance(exc, RuntimeError)
        self.assertIn(
            "a value published during 'prepare_page_build' by page group "
            "'default' could not be loaded in the main process: "
            "TypeError",
            str(exc),
        )

    def test_build_result_that_cannot_be_loaded_is_reported(self):
        for strategy, expected in (
            ("independent", "build result of page group 'default' was sent "
             "by its worker process, but could not be loaded in the main "
             "process"),
            ("lockstep", "the build result of page group 'default' could "
             "not be loaded in the main process: TypeError"),
        ):
            with self.subTest(strategy=strategy):
                exc = self.build_and_catch("misc two arguments", strategy)
                self.assertIsInstance(exc, RuntimeError)
                self.assertIn(expected, str(exc))

class UnpicklablePage(Page):
    def __init__(self):
        self.callback = lambda: None    # cannot be pickled

def build_with_unpicklable(where, strategy):
    site = Site(
        {
            "default_layout": TextLayout(),
            "auto_write_exported_site_build_files": False,
            "build_strategy": strategy,
            "enable_parallel_build": True,
            "parallel_build_backend": "process",
        },
        [("/ok.html", Page(), "fine")],
    )
    if where == "page":
        site.add_page("/bad.html", UnpicklablePage(), "broken")
    elif where == "processor":
        site.add_page("/also-ok.html", Page(), "broken")
        site.add_processor(
            "post_build_pages", lambda context: None, "broken"
        )
    elif where == "site_data":
        site.site_data["callback"] = lambda: None
    faulthandler.dump_traceback_later(120, exit=True)
    try:
        site.build_site()
    finally:
        faulthandler.cancel_dump_traceback_later()

class PageGroupSendTest(unittest.TestCase):
    def test_what_cannot_be_sent_is_named_with_any_start_method(self):
        # with the "fork" start method (the default on Linux before
        # Python 3.14), lockstep workers used to receive their page
        # groups without pickling, so such a site built there and
        # failed elsewhere, with an error that named no page group
        for where, expected in (
            ("page", "page '/bad.html' of page group 'broken'"),
            ("processor", "a 'post_build_pages' processor of page group "
             "'broken'"),
            ("site_data", "site_data['callback'] of page group 'fine'"),
        ):
            for strategy in ("independent", "lockstep"):
                with self.subTest(where=where, strategy=strategy):
                    with self.assertRaises(TypeError) as cm:
                        build_with_unpicklable(where, strategy)
                    message = str(cm.exception)
                    self.assertIn(
                        expected + " cannot be sent to a worker process",
                        message,
                    )
                    self.assertIn("must be picklable", message)

class ConfigCheckedFirstTest(unittest.TestCase):
    def test_typos_are_reported_before_prepare_site(self):
        calls = []

        class RecordingPage(Page):
            def prepare_site(self, context):
                calls.append(context.current_page_path)

        for key, value in (
            ("build_strategy", "lockstpe"),
            ("parallel_build_backend", "proces"),
        ):
            with self.subTest(key=key):
                site = Site(
                    {
                        "default_layout": TextLayout(),
                        "auto_write_exported_site_build_files": False,
                        key: value,
                    },
                    [("/a", RecordingPage())],
                )
                with self.assertRaises(ValueError):
                    site.build_site()
                self.assertEqual(calls, [])

if __name__ == "__main__":
    unittest.main()
