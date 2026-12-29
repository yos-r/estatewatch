# EstateWatch working instructions

Read spec-p0.md for the master specification and PROGRESS.md for the active milestone. Complete each milestone with a working vertical slice, then stop for review. Begin with a short engineering explanation, alternatives, acceptance criteria and time estimate. Work in reviewable increments and report measured results.

For each source, check public entry points and access conditions before implementing. Record verified selectors, response paths, identity, pagination, field mapping and unknowns in docs/sources. Use the simplest sufficient transport, respect scopes and bounded request rates, and stop on denied access. Keep live smoke tests explicit. Keep parser and integration tests independent of live websites. Use sanitized, minimized fixtures.

Both languages must follow shared/schemas/listing.schema.json, the shared dictionaries and the canonicalization decision. Keep monetary values as three-place decimal strings in JSON and DECIMAL in MySQL. Leave unknown values null and record ambiguities. Omit unnecessary personal contact data. Treat source IDs as source-scoped and keep database writes transactional. Never infer inactivity from bounded collection.

Before marking a milestone complete, run its tests, record reproducible commands and observed output, and update PROGRESS.md, LEARNING.md, INTERVIEW.md, LIMITATIONS.md and DEMO.md. Add five answered interview questions, two scenarios and one unsolved coding exercise per milestone. Distinguish implementation, offline tests, live verification, experiments, planned work and blockers. P0.2 requires a separate start.
