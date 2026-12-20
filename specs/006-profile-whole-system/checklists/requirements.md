# Specification Quality Checklist: Whole-system profiling for discovery

**Purpose** Check that a workstation operator and an independent reviewer can
use the requirements to judge the profile and its analysis before planning.

**Created** 2026-12-19

**Feature** [Spec 006](../spec.md)

## Content Quality

- [x] The specification leaves languages, frameworks and interfaces to planning.
- [x] The stories focus on operator time, trustworthy measurements and research decisions.
- [x] A reader can follow the analysis and its limits without inspecting the learner.
- [x] All mandatory sections of the resolved feature template are present.

## Requirement Completeness

- [x] No unresolved clarification markers remain.
- [x] Each functional requirement has an unambiguous, testable outcome.
- [x] Success criteria include measurable results and examples.
- [x] Success can be assessed independently of the implementation.
- [x] Each story has an independent test and concrete acceptance scenarios.
- [x] Edge cases cover incomplete evidence, changed conditions, stalls and interruptions.
- [x] The scope separates investigation from optimization and deployment.
- [x] Dependencies, measurement defaults and replay assumptions are explicit.

## Feature Readiness

- [x] All functional requirements have corresponding acceptance evidence.
- [x] Scenarios cover capture, diagnosis and offline prioritization.
- [x] The outcomes distinguish a valid assessment from missing or misleading evidence.
- [x] The specification leaves technical design decisions open for planning.

## Notes

The first review found three gaps. FR-008 asked for “typical and tail delays”
without specifying which delays could be compared. FR-014 asked for “measured
compute and data movement limits” without a check that distinguishes the two.
SC-002 called for a “coverage gap” without saying how an incomplete ordinary
window affects claims about the whole run.

In the second review all 16 items passed. FR-008 now requires interval-specific
counts and percentiles. SC-006 checks a reproducible bandwidth bound. SC-002
limits conclusions from shortened runs and explicitly requires reviewers to
“withhold whole-run estimates if the ordinary pass is invalid.”

| Requirements | Story | Acceptance evidence |
| --- | --- | --- |
| FR-001, FR-002, FR-003, FR-004 | 1 | SC-001 and SC-002 cover CPU rehearsal, source safety, one workstation invocation, resume and coverage. |
| FR-005, FR-006 | 2 | SC-003 checks rates, denominators, work in flight and discovery credit. |
| FR-007, FR-008, FR-009, FR-010, FR-011 | 2 | SC-004 and SC-008 check known delays, attribution and ordinary phase accounting. |
| FR-012, FR-013 | 2 | SC-004 and SC-005 check time windows, overlapping work and unexplained gaps. |
| FR-014 | 3 | SC-006 checks capacity limits and incomplete observations. |
| FR-015, FR-016, FR-017 | 1, 3 | SC-003, SC-007 and SC-008 check offline evidence, scenario bounds, prioritization and follow-up decisions. |

These checks assess readiness for planning. They make no claim about
workstation performance or completion of the profile.
