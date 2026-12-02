# ADR 0001: Single Python core with application services and adapters

## Status

Accepted.

## Context

The project needs one battle rule set shared by the CLI, batch jobs and a future web UI.
Splitting simulation, search and data access into services immediately would multiply the
number of places a damage formula could diverge.

## Decision

Use a layered monolith:

- `domain` and `engine`: pure simulation, no I/O, deterministic.
- `optimizer`: legal builds, policies and bounded search, using only engine state.
- `application`: use cases that load data, run search, persist results and aggregate.
- `adapters`: local JSON snapshots, SQLite/JSONL, Data Dragon importer.
- `cli`: one thin entry point. A future HTTP API and UI call the same application layer.

The engine never reads a live data source. Imports are offline and audited.

## Consequences

- One rule set, easy to test and reproduce.
- No microservice overhead or distributed consistency problems in v1.
- Module boundaries are enforced by dependency direction: domain/engine do not import
  application/adapters.
