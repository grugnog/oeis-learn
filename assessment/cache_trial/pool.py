"""Exercise either manager with the same private CPU trial worker entry point."""

from contextlib import ExitStack, closing, contextmanager
from functools import partial
from unittest.mock import patch

from .client import Client, Prepared


def _worker(pipe, catalog, handler, *, config, indexed, admission, visible):
    # Both managers start a fresh interpreter. Keep these overrides local
    # to the assessment child, including after a replacement.
    from oeis_learn import _native, rewrite, tested, workers

    if indexed:
        _native.configure_indexed(*indexed)
    with ExitStack() as stack:
        if admission:
            from .admission import audit

            stack.enter_context(
                patch.object(workers, "audit_job", partial(audit, use_visible=visible))
            )
        if config is not None:
            original = rewrite.comparison_key
            client = None

            def prepare(*args):
                identity, indices = original(*args)
                return Prepared.freeze("comparison", identity), indices

            def connect(path):
                nonlocal client
                client = stack.enter_context(closing(Client(path, config)))
                return client

            def guarded(fn):
                def execute(*args, **kwargs):
                    try:
                        return fn(*args, **kwargs)
                    finally:
                        # A transient result or exception may skip put().
                        if client is not None:
                            client.release()

                return execute

            stack.enter_context(patch.object(tested, "TestedStore", connect))
            stack.enter_context(patch.object(rewrite, "comparison_key", prepare))
            for name in ("audit_job", "archived_witness"):
                stack.enter_context(
                    patch.object(workers, name, guarded(getattr(workers, name)))
                )
        workers.worker(pipe, catalog, handler)


@contextmanager
def pool(
    manager,
    catalog,
    path,
    *,
    config=None,
    indexed=None,
    admission=False,
    visible=False,
    **options,
):
    """Keep the service alive outside this context until all slots retire."""
    from oeis_learn import workers

    with ExitStack() as stack:
        if visible and not admission:
            raise ValueError("visible reuse requires typed admission")
        if config is not None or indexed or admission:
            entry = partial(
                _worker,
                config=config,
                indexed=indexed,
                admission=admission,
                visible=visible,
            )
            stack.enter_context(patch.object(workers, "worker", entry))
        active = stack.enter_context(closing(manager(str(catalog), **options)))
        active.tested_path = str(path)
        yield active
