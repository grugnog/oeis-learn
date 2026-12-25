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


def published(t=10, n=1):
    """An ordinary interval can lose members while work counters increase."""
    bands = dict(zip(("20-99", "100-999", "1000-9999", "10000-99999", "100000+"),
                     (10 - 2*n, n, 0, 0, 0), strict=True))
    return dict(live(t, n), qualification_policy="oeis-original-pairs/v4",
                policy_epoch=7, membership_generation=n, catalog_snapshot="d"*64,
                qualified_entries_by_band=bands, sequences_solved=sum(bands.values()),
                verification=dict(guest_calls=3*n, checked=2*n, positions=4*n, pairs=8*n,
                                  arrivals=2*n, exclusions=5*n, programs=n, fuel=13*n,
                                  groups=n, stop_mismatch=n, tier_64000000=n, reused=n, pending=10-n,
                                  oldest_age=n, withdrawal=n, losses=n, used=2*n, sampled=3*n,
                                  secret_terms=1212121212, stop_private=9191919191),
                current_discovery=dict(first_current=n, first_historical=n, by_route={"cross_target": n},
                    by_strategy={"model": n}, by_band={"100000+": n}, indirect={}, earlier={},
                    alternative=0, inherited=0, retried=0),
                allocation=dict(counts=dict(fit_attempts=4*n)),
                reviews=[{"entry": "PRIVATE-canary", "prompt": "PRIVATE-canary"}],
                evaluation_profile={
                    "check.worker_ns": dict(count=n, total=n*8, max=8, bins={"4": n}),
                    "rare.reply_bytes": dict(count=n, total=n*4, max=4, bins={"3": n}),
                    "private.raw": dict(secret="PRIVATE-canary")})
