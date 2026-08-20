# ADR 0001: Modular monolith for MVP

## Status
Accepted.

## Context
The product includes mobile, web, payments, loyalty and equipment integration, but the initial team and pilot scope are limited.

## Decision
Use one FastAPI deployment with isolated domain modules. Use workers only for non-critical background tasks. Keep the payment webhook transaction synchronous and durable before scheduling follow-up tasks.

## Consequences
- Faster initial delivery.
- Easier local development and deployment.
- Module boundaries must be enforced in code review.
- Services can be extracted later based on measured load and ownership needs.
