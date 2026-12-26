# Specification Quality Checklist: Discovery coordination

**Purpose** Check that the proposed migration has testable user outcomes and
preserves the evidence and recovery guarantees of Spec 008.

**Created** 2026-12-25

**Feature** [Spec 009](../spec.md)

## Content Quality

- [x] The requested migration is identified in the input. Engineering choices are kept in the [scope note](../scoping.md).
- [x] The goal prioritizes finished checks and useful training feedback.
- [x] Researcher, operator and maintainer examples can be judged without reading code.
- [x] The resolved template sections appear in order.

## Requirement Completeness

- [x] No unresolved clarification markers remain.
- [x] Requirements use precise and testable terms for completed work and reuse.
- [x] Success criteria provide measurable rates, denominators and comparisons.
- [x] Outcomes can be checked without a particular language, library or storage engine.
- [x] Each story contains an independent test and explicit acceptance scenarios.
- [x] Edge cases cover gaps, duplicate replies, stale work, suspension, lost workers, storage and update failures.
- [x] Scope excludes changes to search, evidence and model policy.
- [x] Assumptions identify the governing contracts, reference and conditions for device evidence.

## Feature Readiness

- [x] Every functional requirement has an observable acceptance condition.
- [x] Scenarios cover the primary researcher, operator and maintainer workflows.
- [x] Decisions distinguish a local cost reduction from a benefit to discovery.
- [x] The specification leaves implementation mechanisms to planning.

## Notes

First review found two ambiguities. FR-004 said “Reuse an uninterrupted
computation once”, which could limit the number of recipients that benefit.
SC-005 and SC-006 used “resolved recipients” and “time to first successful
training use” without defining how to count retries, cached answers and
offers still waiting at the close.

Second review resolved both. FR-004 requires “at most once” for execution
and sharing with “every applicable recipient”. The resolved-recipient
definition excludes reused verdicts. SC-005 handles an empty denominator.
SC-006 follows equal offer cohorts and reports the fraction still waiting.

| Requirement group | Observable checks |
| --- | --- |
| FR-001–006 | Stories 1 and 3, SC-001, SC-003 and SC-004 cover exact evidence, continuation, failure and publication. |
| FR-007–011 | Story 2, SC-002 and SC-003 cover hidden evidence, repeatability, update order and recovery. |
| FR-012–016 | Stories 3 and 4, SC-003, SC-004 and SC-007 cover progress, repairs, prior saves and operations. |
| FR-017–022 | Story 5, SC-005–008 cover fair measurements, diagnostic costs, retained evidence and adoption. |

This review establishes readiness for planning. Implementation and performance
remain to be demonstrated.
