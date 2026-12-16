# Database

**Status: Waiting for the owner's schema.** The owner will hand over his database schema soon. Until then this file holds no tables, relationships or SQL of our own, so nothing is built on a guess. Our earlier design is kept in the team's working repository (before 13 Dec 2026) and can be compared with his schema when it arrives.

## What is already decided

- **The database itself:** PostgreSQL 18.6, used through SQLAlchemy 2.1.10 and Alembic 1.20.1 migrations (`tdrs/T002`). This is a technology choice, not a schema, so it stands.
- **The business rules the schema must support** are in the PRDs (`P001`–`P014`), for example one device per truck (`P007`), no double-booked truck or driver (`P008`), a Draft shipment without a company (`P008`), and an activity log nobody can change (`P013`).

## When the owner's schema arrives

1. Copy it here, with every table and relationship explained (the ERD).
2. Compare it with the deck's reference model (slide 14) and with the PRDs, and write down every change we need, with the reason and the date.
3. Show how the key rules are enforced (deck slide 13): one active installation per device, a shipment's truck and driver belong to its company, no double booking.
4. Mark this file Accepted again after the team reviews it.
5. Run `/groom-task` on every task waiting for it (`tasks/T002`–`tasks/T014`), so each one's Database step is written from the real schema.
