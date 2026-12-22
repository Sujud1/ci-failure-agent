import queue
import threading
import time


class Job:
    def __init__(self, fn, *args):
        self.fn, self.args = fn, args
        self.result = None
        self.done = threading.Event()

    def wait(self, timeout: float | None = None) -> bool:
        return self.done.wait(timeout)


class Worker:
    """Background worker that processes jobs in batches (simulated I/O latency)."""

    BATCH_DELAY = 0.2

    def __init__(self):
        self._q: queue.Queue[Job] = queue.Queue()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def submit(self, fn, *args) -> Job:
        job = Job(fn, *args)
        self._q.put(job)
        return job

    def _loop(self):
        while True:
            job = self._q.get()
            time.sleep(self.BATCH_DELAY)
            job.result = job.fn(*job.args)
            job.done.set()
