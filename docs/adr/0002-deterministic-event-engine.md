# ADR 0002: Deterministic event-driven engine with batch death checks

## Status

Accepted.

## Context

Fixed time steps waste work and blur cast timing. Floating-point timestamps and container
iteration order make results irreproducible. A naive per-event loop also gives side A an
advantage whenever both sides land a lethal effect in the same millisecond.

## Decision

- Integer millisecond timestamps; events sort by `(time, phase, sequence)`.
- A global monotonic sequence number is the final tie breaker.
- Events at one timestamp phase as documented in `docs/simulation-rules.md`.
- All events sharing a timestamp resolve before deaths are finalised. A mutual kill is a
  draw; neither side's event is dropped because the other side's event sorted first.
- Battle state is recreated for every simulation. Search never mutates a live state or a
  champion definition.
- Policies only request actions; the engine validates cooldown/resource/CC and owns all
  state transitions.

## Consequences

- Reproducible logs and side-symmetric results.
- Search can evaluate many alternatives cheaply and deterministically.
- Same-timestamp semantics are explicit and tested.
- The engine is not frame-accurate: movement, projectiles and cast interruption are out of
  scope for v1.
