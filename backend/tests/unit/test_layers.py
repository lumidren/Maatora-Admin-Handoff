"""Static AST enforcement of the four-layer backend dependency rules (architecture.md)."""

import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "app"

_ALLOWED_CORE_BY_LAYER: dict[str, frozenset[str]] = {
    "actions": frozenset(
        {
            "app.core.auth",
            "app.core.database",
            "app.core.errors",
            "app.core.logging",
            "app.core.settings",
        }
    ),
    "cli": frozenset(
        {
            "app.core.auth",
            "app.core.database",
            "app.core.errors",
            "app.core.logging",
            "app.core.settings",
        }
    ),
    "services": frozenset(
        {
            "app.core.auth",
            "app.core.database",
            "app.core.errors",
            "app.core.logging",
            "app.core.settings",
        }
    ),
    "repositories": frozenset(
        {
            "app.core.database",
            "app.core.errors",
            "app.core.settings",
        }
    ),
    "models": frozenset(
        {
            "app.core.database",
        }
    ),
    "schemas": frozenset(
        {
            "app.core.errors",
        }
    ),
    "core": frozenset(
        {
            "app.core.auth",
            "app.core.database",
            "app.core.errors",
            "app.core.logging",
            "app.core.settings",
        }
    ),
    "main": frozenset(
        {
            "app.core.auth",
            "app.core.database",
            "app.core.errors",
            "app.core.logging",
            "app.core.settings",
        }
    ),
}

_ALLOWED_APP_PREFIXES_BY_LAYER: dict[str, tuple[str, ...]] = {
    "actions": ("app.actions", "app.services", "app.schemas", "app.core"),
    "cli": ("app.cli", "app.services", "app.schemas", "app.core"),
    "services": ("app.services", "app.repositories", "app.schemas", "app.core"),
    "repositories": ("app.repositories", "app.models", "app.schemas", "app.core"),
    "models": ("app.models", "app.core"),
    "schemas": ("app.schemas", "app.core"),
    "core": ("app.core",),
    "main": ("app.main", "app.actions", "app.services", "app.schemas", "app.core"),
}

_FORBIDDEN_EXTERNAL_BY_LAYER: dict[str, frozenset[str]] = {
    "services": frozenset({"fastapi", "starlette"}),
    "repositories": frozenset({"fastapi", "starlette"}),
    "models": frozenset({"fastapi", "starlette"}),
    "schemas": frozenset({"fastapi", "starlette"}),
    "core": frozenset({"fastapi", "starlette"}),
}


def _classify_layer(rel_path: Path) -> str | None:
    parts = rel_path.parts
    if not parts:
        return None
    if len(parts) == 1:
        if parts[0] == "main.py":
            return "main"
        if parts[0] == "cli.py":
            return "cli"
        return None
    top_dir = parts[0]
    if top_dir in {"actions", "services", "repositories", "models", "schemas", "core"}:
        return top_dir
    return None


def _extract_imported_modules(source: str, filename: str) -> list[tuple[int, str]]:
    tree = ast.parse(source, filename=filename)
    imports: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                imports.append((node.lineno, "<relative>"))
                continue
            if node.module:
                imports.append((node.lineno, node.module))
    return imports


def check_source_for_layer_violations(source: str, rel_path: Path) -> list[str]:
    """Return a list of architecture layer violation messages for one Python module."""
    layer = _classify_layer(rel_path)
    if layer is None:
        return []

    violations: list[str] = []
    allowed_prefixes = _ALLOWED_APP_PREFIXES_BY_LAYER[layer]
    allowed_core = _ALLOWED_CORE_BY_LAYER[layer]
    forbidden_external = _FORBIDDEN_EXTERNAL_BY_LAYER.get(layer, frozenset())

    for lineno, module in _extract_imported_modules(source, str(rel_path)):
        if module == "<relative>":
            violations.append(
                f"{rel_path}:{lineno}: relative imports are disallowed; use absolute app.* imports"
            )
            continue

        top_pkg = module.split(".", 1)[0]
        if top_pkg in forbidden_external:
            violations.append(f"{rel_path}:{lineno}: layer '{layer}' must not import '{module}'")
            continue

        if module == "app" or module.startswith("app."):
            if not any(
                module == prefix or module.startswith(f"{prefix}.") for prefix in allowed_prefixes
            ):
                violations.append(f"{rel_path}:{lineno}: layer '{layer}' cannot import '{module}'")
                continue

            if module == "app.core" or module.startswith("app.core."):
                core_parts = module.split(".")
                core_submodule = ".".join(core_parts[:3])
                if core_submodule not in allowed_core:
                    violations.append(
                        f"{rel_path}:{lineno}: layer '{layer}' cannot import '{module}'"
                    )

    return violations


# Dependency-injection rules on top of the layers: services see only the repository
# Protocols; the composition root is the one services module that may build concrete
# repositories; the contracts and the in-memory side never touch SQLAlchemy or models.
_COMPOSITION_ROOT = Path("services/container.py")
_SERVICE_FORBIDDEN_PREFIXES: tuple[str, ...] = (
    "sqlalchemy",
    "app.models",
    "app.core.database",
    "app.repositories.postgres",
    "app.repositories.inmemory",
    "app.repositories.query_utils",
)
_DB_FREE_REPOSITORY_PARTS: tuple[tuple[str, ...], ...] = (
    ("repositories", "protocols.py"),
    ("repositories", "inmemory"),
)
_DB_PREFIXES: tuple[str, ...] = ("sqlalchemy", "psycopg", "app.models", "app.core.database")


def _matches(module: str, prefixes: tuple[str, ...]) -> bool:
    return any(module == prefix or module.startswith(f"{prefix}.") for prefix in prefixes)


def check_source_for_di_violations(source: str, rel_path: Path) -> list[str]:
    """Return dependency-injection rule violations for one module under ``app/``."""
    violations: list[str] = []
    imports = _extract_imported_modules(source, str(rel_path))
    parts = rel_path.parts
    if parts and parts[0] == "services" and rel_path != _COMPOSITION_ROOT:
        for lineno, module in imports:
            if _matches(module, _SERVICE_FORBIDDEN_PREFIXES):
                violations.append(
                    f"{rel_path}:{lineno}: services depend on repository Protocols only, "
                    f"not '{module}' (wire concrete classes in {_COMPOSITION_ROOT})"
                )
    if any(parts[: len(prefix)] == prefix for prefix in _DB_FREE_REPOSITORY_PARTS):
        for lineno, module in imports:
            if _matches(module, _DB_PREFIXES):
                violations.append(f"{rel_path}:{lineno}: must stay database-free, not '{module}'")
    return violations


def check_directory_for_layer_violations(app_root: Path = APP_ROOT) -> list[str]:
    """Scan all Python modules under ``app/`` and return every layer violation."""
    violations: list[str] = []
    for py_file in sorted(app_root.rglob("*.py")):
        rel_path = py_file.relative_to(app_root)
        source = py_file.read_text(encoding="utf-8")
        violations.extend(check_source_for_layer_violations(source, rel_path))
        violations.extend(check_source_for_di_violations(source, rel_path))
    return violations


def test_clean_codebase_has_no_layer_violations() -> None:
    """Every module in backend/app/ obeys the four-layer dependency rules."""
    violations = check_directory_for_layer_violations(APP_ROOT)
    assert violations == [], "Architecture layer violations found:\n" + "\n".join(violations)


def test_layer_checker_rejects_forbidden_cross_layer_imports() -> None:
    """The checker catches layer skips, upward imports, and forbidden core submodules."""
    forbidden_cases = [
        (Path("actions/truck_actions.py"), "from app.repositories import truck_repository\n"),
        (Path("actions/truck_actions.py"), "from app.models import truck\n"),
        (Path("cli.py"), "from app.repositories import admin_repository\n"),
        (Path("services/truck_service.py"), "from app.models import truck\n"),
        (Path("services/truck_service.py"), "from app.actions import truck_actions\n"),
        (Path("services/truck_service.py"), "from fastapi import HTTPException\n"),
        (Path("repositories/truck_repository.py"), "from app.services import truck_service\n"),
        (Path("repositories/truck_repository.py"), "from app.core.auth import require_admin\n"),
        (Path("models/truck.py"), "from app.repositories import truck_repository\n"),
        (Path("main.py"), "from app.repositories import truck_repository\n"),
    ]
    for rel_path, source in forbidden_cases:
        violations = check_source_for_layer_violations(source, rel_path)
        assert violations, f"Expected violation for {rel_path}: {source!r}"


def test_layer_checker_allows_valid_intra_layer_and_allowlisted_core_imports() -> None:
    """Valid intra-layer imports and explicit core allowlist imports pass."""
    valid_cases = [
        (
            Path("actions/truck_actions.py"),
            "from app.actions import file_upload\n"
            "from app.services.container import ServiceContainer\n"
            "from app.schemas.base import PaginationParams\n"
            "from app.core.database import get_db\n"
            "from app.core.auth import require_admin\n",
        ),
        (
            Path("services/truck_service.py"),
            "from app.services.activity_service import ActivityService\n"
            "from app.repositories.protocols import TruckRepository, UnitOfWork\n"
            "from app.core.errors import EditConflictError\n",
        ),
        (
            Path("repositories/postgres/truck.py"),
            "from app.repositories.query_utils import escape_ilike\n"
            "from app.models import truck\n"
            "from app.core.database import Base\n"
            "from app.core.errors import AlreadyExistsError\n",
        ),
    ]
    for rel_path, source in valid_cases:
        assert check_source_for_layer_violations(source, rel_path) == []
        assert check_source_for_di_violations(source, rel_path) == []


def test_di_checker_rejects_concrete_storage_outside_the_composition_root() -> None:
    """Services may not reach past the Protocols; contracts and RAM repos stay DB-free."""
    forbidden_cases = [
        (Path("services/truck_service.py"), "from sqlalchemy.orm import Session\n"),
        (Path("services/truck_service.py"), "from app.repositories.postgres import X\n"),
        (Path("services/truck_service.py"), "from app.repositories.inmemory.store import S\n"),
        (Path("services/truck_service.py"), "from app.core.database import get_db\n"),
        (Path("repositories/protocols.py"), "from sqlalchemy.orm import Session\n"),
        (Path("repositories/inmemory/truck.py"), "from app.models.truck import Truck\n"),
    ]
    for rel_path, source in forbidden_cases:
        assert check_source_for_di_violations(source, rel_path), f"{rel_path}: {source!r}"
    root_source = (
        "from sqlalchemy.orm import Session\n"
        "from app.repositories.postgres import PostgresTruckRepository\n"
        "from app.repositories.inmemory.store import InMemoryStore\n"
    )
    assert check_source_for_di_violations(root_source, Path("services/container.py")) == []
