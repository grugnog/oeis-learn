"""Independent checks for the stopped conversion and training period."""
from contextlib import closing

from oeis_learn.run import Run


def test_stopped_input(stopped_publication):
    case = stopped_publication
    with closing(Run(case.catalog, case.state, "cpu", inspect_only=True)) as run:
        assert run.archive.generation == 2
        assert run.archive.verified_structures == len(case.expected)
        assert run.events.snapshot() == case.credit
        assert run.writer.version == case.version
        assert run.archive.db.execute("SELECT count(*) FROM clean_events").fetchone()[0] == 5
    assert len(list(case.state.glob("model-*.pt"))) == 2
