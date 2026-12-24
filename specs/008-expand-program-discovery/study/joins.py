"""Temporary one-thread bulk pivot joins with identical full row verification."""
from array import array
import json
from pathlib import Path
import resource
import sys
import time


def words(name):
    data = array("I")
    data.frombytes(Path(name).read_bytes())
    return data


def grid():
    # Every row gets exactly one required pivot. Never generate the full
    # product of all common values, and never treat a pivot hit as a match.
    order, data = words("eporder"), words("grid")
    rank = [0] * len(order)
    for j, p in enumerate(order):
        rank[p] = j
    starts, pp, vv = (array("I") for _ in range(3))
    start = 0
    while start < len(data):
        starts.append(start)
        end = start + 1 + 2 * data[start]
        pivot = min(range(start + 1, end, 2), key=lambda j: rank[data[j]])
        pp.append(data[pivot])
        vv.append(data[pivot+1])
        start = end
    return (data, starts, sorted(set(pp))), (array("I", range(len(pp))), pp, vv)


def polars(pivots):
    import polars as pl

    if pl.thread_pool_size() != 1:
        raise ValueError("set POLARS_MAX_THREADS=1")

    def table(name, columns):
        return pl.DataFrame(dict(zip([name, "p", "v"], columns)), schema_overrides={
            name: pl.UInt32, "p": pl.UInt32, "v": pl.UInt32})

    prompts = table("id", pivots)

    def join(columns):
        return prompts.join(table("q", columns), on=["p", "v"]).select("q", "id").rows()

    return join


def duckdb(pivots):
    import duckdb

    con = duckdb.connect(":memory:", config={"threads": 1})
    cols = "unnest(?::UINTEGER[]) AS p, unnest(?::UINTEGER[]) AS v"
    con.execute(f"CREATE TABLE prompts AS SELECT unnest(?::UINTEGER[]) AS id, {cols}",
                [a.tolist() for a in pivots])

    def join(columns):
        return con.execute(f"""
          SELECT q, id FROM prompts
          INNER JOIN (SELECT unnest(?::UINTEGER[]) AS q, {cols}) USING (p, v)
        """, [a.tolist() for a in columns]).fetchall()

    return join


def cases():
    width = len(words("eporder"))
    for name in ("controls", "real"):
        raw = iter(words(name))
        for n in raw:
            yield {next(raw) for _ in range(n)}, [next(raw) for _ in range(width)]


def batches(queries, positions, join, size):
    result = []
    for offset in range(0, len(queries), size):
        qids, pp, vv = (array("I") for _ in range(3))
        for q in range(offset, min(offset + size, len(queries))):
            values = queries[q][1]
            for p in positions:
                qids.append(q)
                pp.append(p)
                vv.append(values[p])  # Include absent (0) keys.
        result.extend(join((qids, pp, vv)))
    return result


def verify(rows, queries, candidates):
    data, starts, pivots = rows
    seen = [known.union(pivots) for known, _ in queries]
    hits = [[] for _ in queries]
    for q, row in candidates:
        values = queries[q][1]
        start = starts[row]
        for i in range(start + 1, start + 1 + 2 * data[start], 2):
            p = data[i]
            seen[q].add(p)
            if values[p] != data[i+1]:
                break
        else:
            hits[q].append(row)
    for ids in hits:
        ids.sort()
    return hits, [len(s - known) for s, (known, _) in zip(seen, queries, strict=True)]


def measure(timed, action):
    if not timed:
        return action(), [0, 0]
    cpu, wall = time.process_time_ns(), time.perf_counter_ns()
    result = action()
    return result, [time.perf_counter_ns() - wall, time.process_time_ns() - cpu]


def main(engine, operation, seed, reverse):
    timed = operation == "time"
    prepare = {"polars": polars, "duckdb": duckdb}[engine]
    queries = list(cases())
    offset = int(seed) % len(queries)
    queries = queries[offset:] + queries[:offset]
    (rows, pivots), load = measure(timed, grid)
    join, build = measure(timed, lambda: prepare(pivots))
    for size in ((64, 1) if int(reverse) else (1, 64)):
        def probe():
            return batches(queries, rows[2], join, size)

        pairs, cold = measure(timed, probe)
        (hits, calls), tail = measure(timed, lambda: verify(rows, queries, pairs))
        count = len(pairs)
        del pairs
        if timed:
            hot, warm = measure(True, probe)
            checked, hot_tail = measure(True, lambda: verify(rows, queries, hot))
            if len(hot) != count or checked != (hits, calls):
                raise ValueError("unstable join")
            del hot
        else:
            warm = hot_tail = [0, 0]
        print(json.dumps(dict(engine=f"{engine}-{size}", candidates=count, prepare=load,
                              build=build, cold=cold, warm=warm, verification=tail,
                              warm_verification=hot_tail,
                              peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                              hits=hits[-offset:] + hits[:-offset], calls=calls[-offset:] + calls[:-offset])))


if __name__ == "__main__":
    main(*sys.argv[1:])
