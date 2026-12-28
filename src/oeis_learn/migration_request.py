"""Check operator choices against the sealed marker before opening a stopped source."""

from dataclasses import dataclass
from pathlib import Path

from . import migration_stage


@dataclass(frozen=True)
class Operation:
    action: str
    source: Path
    catalog: Path
    destination: Path
    stage: Path | None
    digest: str | None
    layout: str | None
    rows: int | None
    shard_groups: int | None
    retire_loop_probes: bool
    approval: dict | None = None

    @property
    def reviewed(self):
        return self.action in ("apply", "inspect")


def _paths(state_path, catalog_path, destination_path):
    source, catalog = Path(state_path).resolve(), Path(catalog_path).resolve()
    destination = Path(destination_path)
    if destination.is_symlink():
        raise ValueError("refusing indirect migration destination")
    destination = destination.resolve()
    for pinned in (source, catalog):
        if destination.is_relative_to(pinned) or pinned.is_relative_to(destination):
            raise ValueError("migration destination overlaps pinned inputs")
    return source, catalog, destination


def control(state_path, catalog_path, destination_path, digest):
    return Operation("control", *_paths(state_path, catalog_path, destination_path),
                     None, digest, None, None, None, False)


def validate(state_path, catalog_path, destination_path, digest=None, *, stage=None, layout=None,
            estimate=False, resume=False, inspect_only=False, rows=None, shard_groups=None,
            retire_loop_probes=False, **options):
    """Select one transition. Every public write goes through a compact stage."""
    from . import evidence_store

    if any(type(flag) is not bool for flag in (estimate, resume, inspect_only, retire_loop_probes)):
        raise ValueError("invalid migration option, expected a boolean")
    if (sum((estimate, resume, inspect_only)) > 1 or inspect_only and digest is None
            or (estimate or resume) and digest is not None or layout not in (None, "sqlite", "parquet")):
        raise ValueError("invalid staged evidence layout or resume options")
    action = ("estimate" if estimate else "inspect" if inspect_only else "apply" if digest is not None
              else "resume" if resume else "preview")
    source, catalog, destination = _paths(state_path, catalog_path, destination_path)
    if estimate and stage is None:
        stage = destination.with_name("." + destination.name + ".stage")
    if stage is None:
        raise ValueError("a private --stage is required for migration")
    stage = Path(stage).absolute()
    if stage != stage.resolve():
        raise ValueError("indirect migration stage")
    for role in (source, catalog, destination):
        if stage.is_relative_to(role) or role.is_relative_to(stage):
            raise ValueError("migration stage overlaps inputs or destination")
    evidence_store.validate_geometry(128 if rows is None else rows,
                                     evidence_store.SHARD_GROUPS if shard_groups is None else shard_groups)
    approval = None
    if digest is not None:
        approval = migration_stage.check_approval(stage, digest, layout, dict(
            rows=rows, shard_groups=shard_groups, retire_loop_probes=retire_loop_probes))
        layout = approval["storage"]["layout"]
        catalogs = [Path(item["path"]) for item in approval["stage"]["catalogs"]]
        transfer = options.get("archive_transfer")
        previous = options.get("previous_catalog")
        if (str(source) != approval["rollback"]["state"] or str(destination) != approval["destination"]
                or not catalogs or catalog != catalogs[0]
                or previous is not None and Path(previous).resolve() != catalogs[-1]
                or transfer is not None and transfer != approval["target"]["archive_transfer"]):
            raise ValueError("migration stage has stale inputs, policy or destination")
        if options.get("template_count") != (approval.get("reporting") or {}).get("requested"):
            raise ValueError("template reporting choice differs from the approved migration stage")
    return Operation(action, source, catalog, destination, stage, digest, layout or "sqlite",
                     rows, shard_groups, retire_loop_probes, approval)
