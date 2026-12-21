"""Private CPU cache owner. The native batch transaction is the acknowledgement boundary."""

import asyncio
import sys
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from multiprocessing import get_context
from pathlib import Path
from struct import Struct
from tempfile import TemporaryDirectory

from oeis_learn import _native

LOAD, PUT, REJECT, RELEASE = range(4)
REQUEST = Struct("!B16sII")
REPLY = Struct("!??BI")
# After a short overlap a follower may execute independently. This never
# expires the owner or changes the trainer's worker watchdog.
FOLLOW_SECONDS = 0.25
# One outstanding request per worker. Even the largest tested record fits.
LIMIT = 8 << 20
ABSENT = 0xFFFFFFFF


@dataclass(frozen=True)
class Config:
    path: Path
    directory: Path
    size: int
    singleflight: bool
    pid: int


class Broker:
    """Clients own at most one computation. Only complete frames reach the writer."""

    def __init__(self, native, singleflight):
        self.native = native
        self.singleflight = singleflight
        self.pending = deque()
        self.owners = {}
        self.peers = set()
        self.transactions = self.statements = 0
        self.loop = asyncio.get_running_loop()
        self.stop = self.loop.create_future()

    async def execute(self, request):
        ready = self.loop.create_future()
        if not self.pending:
            # Drain already runnable clients together, with no extra timer on sparse work.
            self.loop.call_soon(self.commit)
        self.pending.append((request, ready))
        return await ready

    def commit(self):
        batch = []
        size = 0
        while self.pending and len(batch) < 32:
            (_, _, key, data), _ = self.pending[0]
            size += len(key) + len(data)
            if size > 2 * LIMIT and batch:
                break
            batch.append(self.pending.popleft())
        requests, futures = zip(*batch)
        try:
            outcomes = self.native.apply(list(requests))
            self.transactions += 1
            self.statements += len(requests)
            for future, result in zip(futures, outcomes, strict=True):
                if not future.cancelled():
                    future.set_result(result)
        except (RuntimeError, ValueError, OSError, MemoryError) as error:
            # An unknown persistence outcome invalidates the run. Never retry
            # on this mirror or let the remaining clients publish a receipt.
            if not self.stop.done():
                self.stop.set_exception(error)
            return
        if self.pending:
            self.loop.call_soon(self.commit)

    async def client(self, reader, writer):
        held = None

        def release():
            nonlocal held
            if held is not None:
                self.owners.pop(held).set()
                held = None

        try:
            if len(self.peers) >= 64:
                return
            self.peers.add(writer)
            while True:
                tag, fp, n, m = REQUEST.unpack(await reader.readexactly(REQUEST.size))
                if (
                    tag > RELEASE
                    or n + m > LIMIT
                    or (tag == RELEASE) != (n == 0)
                    or (tag in (LOAD, RELEASE) and m)
                ):
                    return
                key = await reader.readexactly(n)
                value = await reader.readexactly(m)
                wait = 0
                if tag == RELEASE:
                    release()
                    writer.write(REPLY.pack(False, False, False, ABSENT))
                    await writer.drain()
                    continue
                if tag == LOAD:
                    release()
                    if self.singleflight:
                        if key in self.owners:
                            wait = 1
                            try:
                                async with asyncio.timeout(FOLLOW_SECONDS):
                                    while key in self.owners:
                                        await self.owners[key].wait()
                            except TimeoutError:
                                wait = 2
                        if wait != 2:
                            self.owners[key] = asyncio.Event()
                            held = key
                conflict, wrote, row = await self.execute((tag, fp, key, value))
                if tag != LOAD or row is not None:
                    release()
                writer.write(
                    REPLY.pack(
                        conflict, wrote, wait, ABSENT if row is None else len(row)
                    )
                )
                if row is not None:
                    writer.write(row)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            release()
            self.peers.discard(writer)
            writer.close()


async def _serve(control, path, directory, size, singleflight):
    native = _native.CacheBatch(path, directory / "hot", size)
    broker = Broker(native, singleflight)
    server = await asyncio.start_unix_server(broker.client, directory / "owner.sock")

    def stopping():
        broker.loop.remove_reader(control.fileno())
        if not broker.stop.done():
            broker.stop.set_result(None)

    broker.loop.add_reader(control.fileno(), stopping)
    async with server:
        control.send("ready")
        await broker.stop
        # The parent closes all clients first. Finish any fully received
        # mutations before dropping the SQLite connection.
        while broker.pending:
            await asyncio.sleep(0)
        for writer in broker.peers:
            writer.close()
        control.send((broker.transactions, broker.statements))


def _start(*args):
    asyncio.run(_serve(*args))


@contextmanager
def service(path, *, map_bytes=256 << 20, singleflight=True, totals=None):
    """Use a private tested-v2 copy. Every open gets a new shared-memory generation."""
    if not hasattr(_native, "CacheBatch"):
        raise RuntimeError("build the cache-trial extension first")
    if map_bytes and map_bytes < 65536:
        raise ValueError("LMDB needs at least 64 KiB for this trial")
    path = Path(path).resolve()
    ctx = get_context("spawn")
    with TemporaryDirectory(prefix="oeis-cache-") as tmp:
        directory = Path(tmp)
        parent, child = ctx.Pipe()
        writer = ctx.Process(
            target=_start, args=(child, path, directory, map_bytes, singleflight)
        )
        writer.start()
        child.close()
        try:
            try:
                ready = parent.recv()
            except (EOFError, OSError) as error:
                raise RuntimeError("cache writer startup failed") from error
            if ready != "ready":
                raise RuntimeError("cache writer startup failed")
            yield Config(path, directory, map_bytes, singleflight, writer.pid)
        finally:
            try:
                if writer.is_alive():
                    parent.send("stop")
                    transactions, statements = parent.recv()
                    if totals is not None:
                        totals.update(transactions=transactions, statements=statements)
            except (OSError, EOFError):
                pass
            finally:
                parent.close()
                writer.join()
            if writer.exitcode and sys.exception() is None:
                raise RuntimeError(f"cache writer exited with {writer.exitcode}")
