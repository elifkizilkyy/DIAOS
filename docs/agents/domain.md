# Domain docs

Where this repo's domain knowledge lives, for the engineering skills (`/grill-with-docs`,
`/domain-modeling`, `/to-spec`, ...). DIAOS keeps it in `docs/`, not in a `GLOSSARY.md` or `docs/adr/`.

## Before exploring, read these

| What | Where |
|---|---|
| **Glossary** (terms and their meaning) | [`docs/requirements.md`](../requirements.md) §1.3 Definitions |
| Requirements (`REQ-F-…`, `REQ-R-…`, ...) and failure scenarios `S1`–`S9`, with owners | [`docs/requirements.md`](../requirements.md) §3 |
| **Decisions**: open ones and where they get decided | [`docs/requirements.md`](../requirements.md) §6 Open decisions |
| Current services, known reliability problems, planned citation verifier | [`docs/architecture.md`](../architecture.md) |
| Citation verifier flow, with owners and scenarios per step | [`docs/citation-verifier-flow.md`](../citation-verifier-flow.md) |
| Observed failures, with before/after measurements | [`docs/failure-log.md`](../failure-log.md) |

## Use the glossary's vocabulary

Use the terms exactly as defined in §1.3: reference, citing sentence, source, source record,
deterministic match, existence verdict, claim-support verdict, overrule, silent failure, run, clean
run, fault run, baseline, record and replay. Use the verdict values as written (`verified`,
`could_not_verify`, `cannot_tell`, ...).

## Recording terms and decisions

- **New or sharpened term:** add or edit a row in the §1.3 Definitions table of `docs/requirements.md`.
  Don't create a `GLOSSARY.md`.
- **Decision:** when an open decision in §6 is settled, remove its row and write the outcome where it
  applies: the requirement in §3, or `docs/architecture.md` for design decisions. Mention the issue or
  PR that decided it. Don't create `docs/adr/`.
- If output contradicts a requirement or a documented decision, say so explicitly instead of silently
  overriding it.
