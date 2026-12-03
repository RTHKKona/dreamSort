import threading
import unittest

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer

from dreamsort.workers.thread_worker import run_in_thread


class ThreadWorkerTests(unittest.TestCase):
    def test_completion_callback_runs_on_calling_thread(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        parent = QObject()
        loop = QEventLoop()
        main_thread = threading.get_ident()
        result = []
        callback_thread = []

        def on_done(value):
            result.append(value)
            callback_thread.append(threading.get_ident())
            loop.quit()

        thread, _worker = run_in_thread(parent, lambda: 42, on_done=on_done)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()

        self.assertEqual(result, [42])
        self.assertEqual(callback_thread, [main_thread])
        self.assertTrue(thread.wait(1000))


class SubclassedWorkerThreadTests(unittest.TestCase):
    def test_overridden_work_runs_off_the_calling_thread(self):
        from dreamsort.workers.thread_worker import Worker, run_worker

        app = QCoreApplication.instance() or QCoreApplication([])
        parent = QObject()
        loop = QEventLoop()
        seen = []

        class Probe(Worker):
            def work(self):
                seen.append(threading.get_ident())
                self.finished.emit(None)

        thread, _worker = run_worker(parent, Probe(lambda: None),
                                     on_done=lambda _v: loop.quit())
        QTimer.singleShot(5000, loop.quit)
        loop.exec()

        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0], threading.get_ident())
        self.assertTrue(thread.wait(1000))


class WorkerOwnershipTests(unittest.TestCase):
    def test_worker_returns_to_gui_thread_before_deletion(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        parent = QObject()
        loop = QEventLoop()
        owners = []

        thread, worker = run_in_thread(parent, lambda: 1)
        thread.finished.connect(
            lambda: (owners.append(worker.thread()), loop.quit()))
        QTimer.singleShot(5000, loop.quit)
        loop.exec()

        self.assertEqual(owners, [app.thread()])
