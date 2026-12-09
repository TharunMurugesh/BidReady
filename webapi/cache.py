"""A small in-process TTL cache with single-flight: concurrent callers for the same key share one upstream call.

This is what makes repeat searches and fetches answer in under a millisecond, and stops a burst of identical
requests (a page refreshed by many users at once) from turning into a burst of upstream calls.
"""

import threading
import time
from collections import OrderedDict


class TTLCache:
    def __init__(self, max_items=2000):
        self.max = max_items
        self.data = OrderedDict()
        self.lock = threading.Lock()
        self.inflight = {}

    def get(self, key):
        with self.lock:
            hit = self.data.get(key)
            if not hit:
                return None
            exp, value = hit
            if exp < time.time():
                self.data.pop(key, None)
                return None
            self.data.move_to_end(key)
            return value

    def set(self, key, value, ttl):
        if ttl <= 0:
            return
        with self.lock:
            self.data[key] = (time.time() + ttl, value)
            self.data.move_to_end(key)
            while len(self.data) > self.max:
                self.data.popitem(last=False)

    def clear(self):
        with self.lock:
            self.data.clear()

    def get_or_compute(self, key, ttl, compute, cacheable=lambda v: True):
        """-> (value, cached: bool). compute() runs once per key at a time; other callers wait for its result."""
        v = self.get(key)
        if v is not None:
            return v, True
        with self.lock:
            ev = self.inflight.get(key)
            leader = ev is None
            if leader:
                ev = self.inflight[key] = [threading.Event(), None, None]
        if not leader:
            ev[0].wait(timeout=60)
            if ev[2] is not None:
                raise ev[2]
            if ev[1] is not None:
                return ev[1], True
            return compute(), False
        try:
            value = compute()
            ev[1] = value
            if cacheable(value):
                self.set(key, value, ttl)
            return value, False
        except Exception as e:
            ev[2] = e
            raise
        finally:
            ev[0].set()
            with self.lock:
                self.inflight.pop(key, None)
