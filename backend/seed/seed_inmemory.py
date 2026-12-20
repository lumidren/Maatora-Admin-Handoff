"""CLI convenience wrapper to seed the default InMemoryStore."""

from app.services.container import ServiceContainer, get_default_inmemory_store
from app.services.demo_seed import seed_inmemory_demo

__all__ = ["seed_inmemory_demo"]


if __name__ == "__main__":
    seeded = seed_inmemory_demo(ServiceContainer.in_memory(get_default_inmemory_store()))
    print("Seeded in-memory demo data." if seeded else "Demo data already present.")
