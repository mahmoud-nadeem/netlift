# System Analysis and Design (M4): document index

**Task:** T53 ([#65](https://github.com/mahmoud-nadeem/netlift/issues/65)) · **T73 technical-documentation pass:** [#85](https://github.com/mahmoud-nadeem/netlift/issues/85)  
**Status checked:** 5 December 2026

The Markdown files below are the source documents for the M4 design set. T73 updates the architecture, data model and API contract to match the implementation now on `main`. It does not replace the other M4 deliverables or change their original task ownership.

## Design documents

| Section | Task / owner | Source file | PR status |
|---|---|---|---|
| Problem statement, objectives and behavior diagrams | T50 · Mahmoud | [`behaviour.md`](behaviour.md) | PR [#108](https://github.com/mahmoud-nadeem/netlift/pull/108) merged |
| Use-case diagram and descriptions | T46 · Ali | [`use-cases.md`](use-cases.md) | PR [#118](https://github.com/mahmoud-nadeem/netlift/pull/118) merged |
| Architecture, technology stack, component and deployment diagrams | T47/T73 · Mazen | [`architecture.md`](architecture.md) | PR [#114](https://github.com/mahmoud-nadeem/netlift/pull/114) merged; T73 final reconciliation prepared |
| Data model: ERD, logical and physical schema | T48/T73 · Aliaa | [`data-model.md`](data-model.md) | PR [#109](https://github.com/mahmoud-nadeem/netlift/pull/109) merged; T73 final reconciliation prepared |
| Data flow diagrams, wireframes and UI/UX guidelines | T49 · Mohammed | [`dfd-and-ui.md`](dfd-and-ui.md) | PR [#116](https://github.com/mahmoud-nadeem/netlift/pull/116) merged |
| API contract | T45/T73 · Mazen | [`api-contract.md`](api-contract.md) | PR [#112](https://github.com/mahmoud-nadeem/netlift/pull/112) merged; T73 final reconciliation prepared |
| Three frozen interfaces | T36 · Mahmoud | [`interfaces.md`](interfaces.md) | PR [#92](https://github.com/mahmoud-nadeem/netlift/pull/92) merged |
| Test plan | T51 · Mazen | [`test-plan.md`](test-plan.md) | PR [#120](https://github.com/mahmoud-nadeem/netlift/pull/120) merged |

## Inputs

| Input | File | PR status |
|---|---|---|
| Stakeholders | `docs/requirements/01-stakeholders.md` | PR [#97](https://github.com/mahmoud-nadeem/netlift/pull/97) merged |
| User stories and use cases | `docs/requirements/02-user-stories-and-use-cases.md` | PR [#93](https://github.com/mahmoud-nadeem/netlift/pull/93) merged |
| Functional requirements | `docs/requirements/03-functional-requirements.md` | PR [#100](https://github.com/mahmoud-nadeem/netlift/pull/100) merged |
| Non-functional requirements | `docs/requirements/04-non-functional-requirements.md` | PR [#99](https://github.com/mahmoud-nadeem/netlift/pull/99) merged |
| Literature review | `docs/literature-review/` | PRs [#96](https://github.com/mahmoud-nadeem/netlift/pull/96), [#91](https://github.com/mahmoud-nadeem/netlift/pull/91), [#124](https://github.com/mahmoud-nadeem/netlift/pull/124), [#110](https://github.com/mahmoud-nadeem/netlift/pull/110); all merged |
| Project specification | `docs/NetLift_Project_Specification.tex` and `.pdf` | PR [#94](https://github.com/mahmoud-nadeem/netlift/pull/94) merged |

## T73 completion boundary

T73's scope is the final architecture, schema and API technical documentation. The docs distinguish current code from mock-backed, offline-only, conceptual and future features. They do not claim that all entities in the conceptual ERD are mapped, that API scores are persisted, or that the replay/drift endpoints are live production services.

The M4 Markdown design files are on `main` through their listed PRs. Word/PDF compilation and any company-repository upload should be treated as a separate packaging/submission step and verified independently.
