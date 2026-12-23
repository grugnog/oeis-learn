"""Deterministic profiler inputs. All times use nanoseconds unless otherwise stated."""
from hashlib import sha256


def inventory(*roots):
    return {p: sha256(p.read_bytes()).hexdigest() for root in roots for p in root.rglob("*") if p.is_file()}


def events():
    return [dict(kind="kernel", name="gemm", start=0, end=40_000_000),
            dict(kind="copy", name="HostToDevice", start=30_000_000, end=60_000_000, size=512)]


def replies():
    return [("fast", 1, "success"), ("solver", 2, "timeout"), ("solver", 2, "success"),
            ("check", 3, "skipped"), ("check", 1, "success")]


NS = 10**9
REVISION = "a" * 40


def live(t, n, generation=7):
    return dict(monotonic_ns=t*NS, run_id="private-run", catalog_revision="private-revision",
                source_revision=REVISION, save_generation=generation, elapsed_seconds=t,
                fast_workers=2, check_workers=4, solver_workers=3,
                worker_occupancy=dict(session_start_ns=2*NS, pools={}),
                training_metrics=dict(optimizer_steps=n), decoded_tokens=n*20, decoder_steps=n*2,
                proposal_sources={"model": {"submitted": n*10}}, pending_by_stage={"fast": 2},
                queued_by_stage={"fast": 1}, profile_flow={"fast.entered": n, "fast.exited": n},
                settings_history=[{}], worker_failures=0, proposal_deferral_seconds=0,
                proposal_deferral_depths={"samples": 0}, tested_signatures={},
                discovery_clock=dict(from_generation=7, active_seconds=t, save_stalls=generation-7,
                                     scope="active"),
                discovery_events=dict(first_ids=0, first_by_band={}, first_by_route={}, first_by_source={}),
                example_ids=["private-example"])
