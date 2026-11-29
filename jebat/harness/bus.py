"""Fan-in event bus feeding one SSE stream."""
import queue
import threading
import time


class Bus:
    def __init__(self):
        self._subs = []
        self._lock = threading.Lock()
        self.history = []

    def subscribe(self):
        q = queue.Queue()
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def emit(self, event_type, **data):
        ev = {"type": event_type, "ts": time.time(), **data}
        with self._lock:
            self.history.append(ev)
            for q in self._subs:
                q.put(ev)
        return ev
