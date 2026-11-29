"""Portable discovery command surface. Model and proposer imports stay installed."""

COMMANDS = {
    "init": ("reference-campaign", "output"),
    "qualify": ("blueprint", "output"),
    "prepare": ("blueprint", "qualification", "output"),
    "freeze": ("blueprint", "prepared", "qualification", "output"),
    "acceptance": ("campaign", "output"),
    "run": ("campaign", "acceptance", "output"),
    "status": ("run",),
    "pause": ("run",),
    "resume": ("run", "output"),
    "report": ("run", "output"),
    "verify-bundle": ("archive", "output"),
    "assess": ("campaign", "selection", "acceptance", "output"),
}

# Explicit inventory avoids the unrelated legacy rl/progressive harness whose
# tests also begin with test_progressive_. New cases remain in source closure.
CPU_TESTS = (
    "tests/contract/test_round029_oracle.py",
    "tests/contract/test_round029_records.py",
    "tests/contract/test_round029_roles.py",
    "tests/integration/test_round029_donation.py",
    "tests/integration/test_round029_preflight.py",
    "tests/integration/test_round029_probes.py",
    "tests/integration/test_round029_qualification.py",
    "tests/integration/test_round029_resume.py",
    "tests/unit/test_round029_capacity.py",
    "tests/unit/test_round029_confirmation.py",
    "tests/unit/test_round029_supply.py",
    "tests/unit/test_round029_training.py",
    "tests/unit/test_round029_velocity.py",
    "tests/contract/test_round028_routing.py",
    "tests/integration/test_round028_audit.py",
    "tests/integration/test_round028_rehearsal.py",
    "tests/integration/test_round028_receipts.py",
    "tests/integration/test_round028_panels.py",
    "tests/integration/test_round028_timing.py",
    "tests/integration/test_round028_terminal.py",
    "tests/integration/test_round028_pilot.py",
    "tests/integration/test_round028_pilot_resume.py",
    "tests/integration/test_round028_branches.py",
    "tests/integration/test_round028_convergence.py",
    "tests/integration/test_round028_release.py",
    "tests/unit/test_round028_training.py",
    "tests/unit/test_environment_preflight.py",
    "tests/unit/test_oeis_corpus.py",
    "tests/unit/test_progressive_research_inputs.py",
    "tests/unit/test_progressive_research_census.py",
    "tests/unit/test_progressive_preparation_revision.py",
    "tests/unit/test_progressive_round025_successor.py",
    "tests/unit/test_progressive_prepared_materials.py",
    "tests/unit/test_progressive_capability_partitions.py",
    "tests/unit/test_progressive_calibration_storage.py",
    "tests/unit/test_progressive_storage_plan.py",
    "tests/unit/test_progressive_research_roster.py",
    "tests/unit/test_progressive_research_bindings.py",
    "tests/unit/test_progressive_research_feasibility.py",
    "tests/unit/test_progressive_service_calibration.py",
    "tests/unit/test_progressive_scoring_calibration.py",
    "tests/unit/test_progressive_training_timing.py",
    "tests/unit/test_progressive_runtime_timing.py",
    "tests/unit/test_progressive_trajectory.py",
    "tests/unit/test_progressive_calibration_reuse.py",
    "tests/unit/test_progressive_reused_preparation_recovery.py",
    "tests/unit/test_progressive_preparation_retirement.py",
    "tests/unit/test_progressive_streamlined.py",
    "tests/integration/test_progressive_calibration_reuse.py",
    "tests/unit/test_progressive_runtime_reservations.py",
    "tests/unit/test_progressive_preparation_reuse.py",
    "tests/unit/test_progressive_calibration_recovery.py",
    "tests/unit/test_discovery_cleanup.py",
    "tests/unit/test_progressive_qualification_cleanup.py",
    "tests/unit/test_progressive_workstation.py",
    "tests/integration/test_progressive_component_flow.py",
    "tests/integration/test_progressive_reporting.py",
    "tests/integration/test_progressive_short_cycle.py",
    "tests/integration/test_progressive_acceptance_profiles.py",
    "tests/integration/test_progressive_calibration.py",
    "tests/integration/test_progressive_handoff.py",
    "tests/contract/test_progressive_diagnostic_blueprints.py",
    "tests/integration/test_progressive_acceptance.py",
    "tests/contract/test_progressive_assets.py",
    "tests/contract/test_progressive_authority.py",
    "tests/contract/test_progressive_cli.py",
    "tests/contract/test_progressive_evaluation.py",
    "tests/contract/test_progressive_packaging.py",
    "tests/contract/test_progressive_roles.py",
    "tests/integration/test_progressive_preparation.py",
    "tests/integration/test_progressive_lifecycle.py",
    "tests/integration/test_progressive_oeis_preparation.py",
    "tests/integration/test_progressive_evaluation.py",
    "tests/integration/test_progressive_stream.py",
    "tests/integration/test_progressive_runtime.py",
    "tests/unit/test_progressive_baselines.py",
    "tests/unit/test_progressive_budgets.py",
    "tests/unit/test_progressive_recovery_transactions.py",
    "tests/unit/test_progressive_ci.py",
    "tests/unit/test_progressive_cohorts.py",
    "tests/unit/test_progressive_coverage.py",
    "tests/unit/test_progressive_decisions.py",
    "tests/unit/test_progressive_exposure.py",
    "tests/unit/test_progressive_failures.py",
    "tests/unit/test_progressive_freeze.py",
    "tests/unit/test_progressive_study_policy.py",
    "tests/unit/test_progressive_freeze_recovery.py",
    "tests/unit/test_progressive_freeze_progress.py",
    "tests/unit/test_round019_successor.py",
    "tests/unit/test_round020_successor.py",
    "tests/unit/test_progressive_metrics.py",
    "tests/unit/test_progressive_targets.py",
    "tests/unit/test_progressive_scaling.py",
    "tests/unit/test_progressive_dag_decisions.py",
    "tests/unit/test_progressive_commands_lifecycle.py",
    "tests/unit/test_progressive_heartbeat.py",
    "tests/unit/test_progressive_continuation.py",
    "tests/unit/test_progressive_archive.py",
    "tests/unit/test_progressive_yield_audit.py",
    "tests/unit/test_progressive_replay.py",
    "tests/unit/test_progressive_components.py",
    "tests/unit/test_progressive_dossiers.py",
    "tests/unit/test_progressive_polynomial_certificate.py",
    "tests/unit/test_progressive_quarantine.py",
    "tests/contract/test_progressive_sources.py",
    "tests/contract/test_progressive_bundle.py",
    "tests/contract/test_progressive_assessment.py",
    "tests/contract/test_progressive_qualification.py",
    "tests/unit/test_progressive_short_profile.py",
    "tests/unit/test_progressive_combinatorial.py",
    "tests/integration/test_progressive_sources.py",
    "tests/unit/test_progressive_claims.py",
    "tests/unit/test_progressive_component_mining.py",
    "tests/unit/test_progressive_component_search.py",
    "tests/integration/test_progressive_oeis.py",
    "tests/integration/test_progressive_components.py",
    "tests/integration/test_progressive_claims.py",
    "tests/contract/test_progressive_admission.py",
    "tests/unit/test_progressive_sensitivity.py",
    "tests/unit/test_progressive_stream.py",
    "tests/unit/test_progressive_curriculum.py",
    "tests/unit/test_progressive_optimizer.py",
    "tests/unit/test_progressive_optimizer_specifications.py",
    "tests/unit/test_progressive_training_policy.py",
    "tests/unit/test_progressive_trials.py",
    "tests/unit/test_progressive_tuning.py",
    "tests/unit/test_progressive_trial_eligibility.py",
    "tests/unit/test_progressive_trial_scopes.py",
    "tests/unit/test_progressive_outputs.py",
    "tests/unit/test_progressive_diversity_counts.py",
    "tests/unit/test_progressive_supply.py",
    "tests/unit/test_progressive_iteration.py",
    "tests/unit/test_progressive_contingencies.py",
    "tests/unit/test_progressive_contingency_specifications.py",
    "tests/integration/test_progressive_tuning.py",
    "tests/integration/test_progressive_recovery.py",
    "tests/integration/test_progressive_recovery_updates.py",
    "tests/integration/test_progressive_periodic_recovery.py",
    "tests/unit/test_progressive_trial_specifications.py",
    "tests/unit/test_progressive_models.py",
    "tests/unit/test_discovery_readiness.py",
    "tests/integration/test_round029_checkpoint_matrix.py",
    "tests/integration/test_round029_prescore.py",
    "tests/integration/test_round029_comparative_wave.py",
    "tests/integration/test_round029_comparative_roles.py",
    "tests/integration/test_round029_comparative_launcher.py",
    "tests/contract/test_round029_routing.py",
    "tests/integration/test_round029_followup.py",
    "tests/unit/test_round029_supported_wave.py",
)


def register(commands):
    group = commands.add_parser("discovery", help="bounded spec 013 discovery operations")
    operations = group.add_subparsers(dest="operation", required=True)
    velocity = operations.add_parser("round029", help="learning velocity on new OEIS families")
    velocity.add_argument("--action", required=True,
                          choices=("preflight", "status", "qualify", "cpu", "run", "verify", "plan-followup"))
    location = velocity.add_mutually_exclusive_group(required=True)
    location.add_argument("--workspace", help="absolute physical donor workspace")
    location.add_argument("--archive", help="copied round029 report for independent verification")
    velocity.add_argument("--qualification-archive", help="independently retained pre-score archive")
    velocity.add_argument("--authority", help="operator grant for qualify, cpu or run")
    velocity.add_argument("--resume-initialization", metavar="ORIGINAL_COMMIT",
                          help="reopen an existing ordinary initialization with its original worker")
    round028 = operations.add_parser("round028", help="registered learned program search")
    round028.add_argument("--action", choices=("preflight", "audit", "rehearse", "recover-rehearsal", "panels", "timing", "finalize", "pilot", "qualify-pilot", "pilot-status", "release-acceptance", "run", "status", "verify"), required=True)
    round028.add_argument("--replay-budget-seconds", type=int, help="CPU allowance for the single discriminating audit replay")
    round028.add_argument("--selector-repeat-seconds", type=int, help="prospective CPU reservation for an earned selector replication")
    round028.add_argument("--producer-revision", help="full Git SHA that measured the saved rehearsal")
    authority = round028.add_mutually_exclusive_group(required=True)
    authority.add_argument("--workspace", help="absolute physical round027 donor workspace")
    authority.add_argument("--archive", help="copied round028 publication (verify only)")
    round028.add_argument("--qualification-archive", help="independent pre-score receipt for a copied pilot")
    for name, arguments in COMMANDS.items():
        command = operations.add_parser(name)
        for argument in arguments:
            command.add_argument("--" + argument, required=True)


def main(args, root, host_factory):
    from .progressive_commands import main as execute

    return execute(args, root, host_factory)
