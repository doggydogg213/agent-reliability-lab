# Agent Reliability Lab

[![Lab tests](https://github.com/doggydogg213/agent-reliability-lab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/doggydogg213/agent-reliability-lab/actions/workflows/ci.yml)

**Reproducible CI:** Linux and Windows, Python 3.11 and 3.12; the [first verified run](https://github.com/doggydogg213/agent-reliability-lab/actions/runs/52361617243) passed all four jobs with the 13-test suite and synthetic demo. These are deterministic software tests, not LLM evals.

**The model proposes. Deterministic code decides.**

An AI-assisted, reproducible engineering demonstration for a synthetic booking workflow. It illustrates a boundary between **untrusted model output** and **authorized side effects**, without API keys, external services, private product code, or fabricated production metrics.

## Decision architecture

```mermaid
flowchart LR
    A[Agent proposal<br/>untrusted JSON] --> B{Backend authorization}
    T[Trusted actor and request ID] --> B
    B -->|Denied| X[No write]
    B -->|Authorized| C{Validate and normalize}
    C -->|Ambiguous or malformed| H[Human review<br/>no write]
    C -->|Valid| D{Atomic idempotency check}
    D -->|New| S[(SQLite booking)]
    D -->|Same request and intent| R[Replay original result]
    D -->|Same ID, changed intent| X
```

## Run the lab

Requires Python 3.11+; standard library only.

```sh
python reliability.py
python -m unittest -v
```

The demonstration prints:

```text
valid proposal       committed  validated
ambiguous proposal   review     ambiguous_timezone
duplicate delivery   replayed   already_committed
Persisted bookings: 1
```

## What the tests establish

| Scenario | Expected outcome | Writes |
|---|---|---:|
| Valid, authorized proposal | Commit | 1 |
| Ambiguous or invalid input | Require human review | 0 |
| Retry with identical normalized intent | Return original result | 0 additional |
| Same ID with different payload or actor | Deny conflict | 0 additional |
| Missing permission or unexpected field | Deny or review | 0 |
| Two concurrent deliveries | One commit, one replay | 1 total |
| Same request ID in another trusted tenant | Independent result | 1 per tenant |

Thirteen automated tests cover the cases above, including UTC normalization and tenant isolation. The tests are executable evidence about this lab, not a benchmark of an LLM or a claim about deployed systems.

## Engineering trade-offs

- **Authorization is outside the prompt.** An authenticated host supplies `Actor` and a stable request ID per intent; the proposal cannot grant permissions, select a tenant, or change the deduplication key. This lab does not implement authentication itself.
- **Validate before writing.** Explicit field checks and timezone normalization remove ambiguous side effects. Human review is a returned state, not a simulated approval.
- **Idempotency binds intent to identity.** A unique tenant/request key plus a normalized fingerprint rejects a reused key with altered intent; SQLite transactions serialize the check and insert.
- **Keep the model replaceable.** Fixtures stand in for a model response. An actual LLM can sit upstream without becoming the policy enforcement point.

### Deliberate limits

Not a production booking service: no upstream authentication or stable-ID generation, availability/conflict checks across different requests, authentication implementation, external calendar writes, observability integration, human review queue, or distributed failure recovery. In a production multi-service system, the next design decision would be a durable idempotency record and outbox or provider-supported idempotency, paired with traces and task-success evals. No performance or security certification is implied.

## Repository map

- `reliability.py` — deterministic policy, persistence and synthetic demo.
- `test_reliability.py` — reproducible unit and concurrency tests.

**Provenance:** created with AI assistance as a standalone educational lab for Pedro Guerra's technical portfolio. All fixtures are fictional; no proprietary SaaS implementation is reproduced.
