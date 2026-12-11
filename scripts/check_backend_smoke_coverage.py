from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = ROOT / "backend" / "app"
SCRIPTS_ROOT = ROOT / "scripts"

ALLOW_UNCOVERED = {
    # DB/bootstrap infrastructure is covered by app startup, migrations,
    # local_bootstrap and live API smoke, not by direct unit imports.
    "backend/app/db/base.py",
    "backend/app/db/session.py",
    "backend/app/models/base.py",

    # Seed/bootstrap scripts are executed through local_bootstrap/manual setup.
    # They require env variables and a live DB, so they are intentionally not
    # treated as regular unit-test targets.
    "backend/app/db/seed.py",
    "backend/app/db/seed_admin.py",
    "backend/app/db/seed_demo_learning.py",
    "backend/app/db/seed_mintrud_learn_programs.py",
    "backend/app/db/seed_demo_organization.py",
    "backend/app/db/seed_demo_user.py",
    "backend/app/db/seed_org.py",
}

REQUIRED_BACKEND_GUARD_SCRIPTS = [
    "scripts/secret_scan.py",
    "scripts/check_text_encoding.py",
    "scripts/check_source_bom.py",
    "scripts/check_backend_smoke_coverage.py",
    "scripts/check_no_todo_markers.py",
]

REQUIRED_BACKEND_SMOKE_SCRIPTS = [
    "scripts/smoke_auth_rbac.py",
    "scripts/smoke_document_generation_flow.py",
]

EXPLICIT_COVERAGE_HINTS = {
    # test_competition_entry_r1.py exercises the actual authenticated GET route.
    "backend/app/api/v1/competition_entry.py": [
        "/api/v1/competitions/distant-teacher/entry-status",
    ],
    "backend/app/schemas/competition_entry.py": [
        "/api/v1/competitions/distant-teacher/entry-status",
    ],
    "backend/app/api/v1/admin.py": [
        "/api/v1/admin/users",
        "/api/v1/admin/roles",
        "/api/v1/admin/documents",
    ],
    "backend/app/api/v1/router.py": [
        "/api/v1/auth/login",
        "/api/v1/admin/users",
        "/api/v1/org/groups",
    ],
    "backend/app/api/v1/system.py": [
        "/api/v1/ready",
        "/health",
    ],
    "backend/app/main.py": [
        "/api/v1/ready",
        "/health",
    ],
    "backend/app/models/audit_event.py": [
        "/api/v1/admin/audit-events",
    ],
    "backend/app/models/course.py": [
        "/api/v1/admin/courses",
        "/api/v1/courses",
    ],
    "backend/app/models/course_module.py": [
        "admin course module create ok",
        "admin course module update ok",
        "admin course module delete ok",
    ],
    "backend/app/models/course_lesson.py": [
        "admin course lesson create ok",
        "admin course lesson update ok",
        "admin course lesson delete ok",
    ],
    "backend/app/models/lesson_progress.py": [
        "learner complete required account lesson ok",
        "learner completed course lesson update blocked",
        "learner course completion requires required lesson",
    ],
    "backend/app/models/document_record.py": [
        "/api/v1/admin/documents",
        "/api/v1/documents/verify",
    ],
    "backend/app/models/document_generation_event.py": [
        "/api/v1/admin/documents",
        "generation-events",
    ],
    "backend/app/models/enrollment.py": [
        "/api/v1/admin/enrollments",
        "/api/v1/account/courses",
    ],
    "backend/app/models/learning_group.py": [
        "/api/v1/org/groups",
    ],
    "backend/app/models/organization.py": [
        "/api/v1/admin/organizations",
        "/api/v1/org/profile",
    ],
    "backend/app/models/role.py": [
        "/api/v1/admin/roles",
        "/api/v1/admin/permissions",
    ],
    "backend/app/models/user.py": [
        "/api/v1/admin/users",
        "/api/v1/auth/login",
    ],
    "backend/app/schemas/admin.py": [
        "/api/v1/admin/users",
        "/api/v1/admin/roles",
        "/api/v1/admin/documents",
    ],
    "backend/app/schemas/system.py": [
        "/api/v1/ready",
    ],
    "backend/app/services/completion_documents.py": [
        "learner course completion creates draft document",
        "admin completion creates draft document",
        "publish generated completion document",
    ],
}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def collect_backend_files() -> list[Path]:
    return sorted(
        [
            path
            for path in BACKEND_ROOT.rglob("*.py")
            if path.is_file()
            and "__pycache__" not in path.parts
            and "tests" not in path.parts
            and not path.name.startswith("__")
        ],
        key=lambda path: path.as_posix().lower(),
    )


def collect_coverage_text() -> str:
    test_files = sorted(
        [
            path
            for path in (BACKEND_ROOT / "tests").rglob("test_*.py")
            if path.is_file()
        ],
        key=lambda path: path.as_posix().lower(),
    )

    script_files = sorted(
        [
            path
            for path in SCRIPTS_ROOT.rglob("*.py")
            if path.is_file()
            and path.resolve() != Path(__file__).resolve()
        ],
        key=lambda path: path.as_posix().lower(),
    )

    return "\n".join(read_text(path) for path in [*test_files, *script_files])


def app_module_path(path: Path) -> str:
    relative_parts = path.relative_to(BACKEND_ROOT).with_suffix("").parts
    return "app." + ".".join(relative_parts)


def get_backend_smoke_guard_diagnostics(coverage_text: str) -> dict[str, object]:
    required_scripts = [
        *REQUIRED_BACKEND_GUARD_SCRIPTS,
        *REQUIRED_BACKEND_SMOKE_SCRIPTS,
    ]
    missing_script_files = [
        item for item in required_scripts if not (ROOT / item).exists()
    ]
    explicit_hints_total = sum(len(hints) for hints in EXPLICIT_COVERAGE_HINTS.values())
    explicit_hint_hits_total = sum(
        1
        for hints in EXPLICIT_COVERAGE_HINTS.values()
        for hint in hints
        if hint in coverage_text
    )

    return {
        "requiredScriptsTotal": len(required_scripts),
        "guardScriptsTotal": len(REQUIRED_BACKEND_GUARD_SCRIPTS),
        "smokeScriptsTotal": len(REQUIRED_BACKEND_SMOKE_SCRIPTS),
        "missingScriptFiles": missing_script_files,
        "backendFilesTotal": len(collect_backend_files()),
        "explicitHintFilesTotal": len(EXPLICIT_COVERAGE_HINTS),
        "explicitHintsTotal": explicit_hints_total,
        "explicitHintHitsTotal": explicit_hint_hits_total,
        "allowedUncoveredTotal": len(ALLOW_UNCOVERED),
    }


def has_explicit_coverage_hint(relative_path: str, coverage_text: str) -> bool:
    hints = EXPLICIT_COVERAGE_HINTS.get(relative_path, [])

    return any(hint in coverage_text for hint in hints)



def has_module_execution(module_path: str, sources=None) -> bool:
    """Recognize executable subprocess argv, never comments or source strings."""
    import ast
    if sources is None:
        sources = [read_text(p) for p in (BACKEND_ROOT / "tests").glob("test_*.py")]
    for source in sources:
        try: tree = ast.parse(source)
        except SyntaxError: continue
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) or not function.name.startswith("test_"):
                continue
            for call in ast.walk(function):
                if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute): continue
                if not isinstance(call.func.value, ast.Name) or call.func.value.id != "subprocess" or call.func.attr not in {"run", "check_output", "check_call", "Popen"}: continue
                if not call.args or not isinstance(call.args[0], (ast.List, ast.Tuple)): continue
                argv = call.args[0].elts
                if len(argv) < 3: continue
                executable = argv[0]
                trusted = (isinstance(executable, ast.Attribute) and isinstance(executable.value, ast.Name) and executable.value.id == "sys" and executable.attr == "executable") or (isinstance(executable, ast.Constant) and executable.value in {"python", "python3"})
                if trusted and isinstance(argv[1], ast.Constant) and argv[1].value == "-m" and isinstance(argv[2], ast.Constant) and argv[2].value == module_path:
                    return True
    return False


def collect_package_module_imports(sources):
    """Recognize actual absolute import syntax in pytest sources."""
    import ast

    imported = set()

    for source in sources:
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue

        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue

            if node.level != 0 or not node.module:
                continue

            if not (
                node.module == "app"
                or node.module.startswith("app.")
            ):
                continue

            for alias in node.names:
                if alias.name != "*":
                    imported.add(
                        node.module + "." + alias.name
                    )

    return frozenset(imported)


from functools import lru_cache


@lru_cache(maxsize=1)
def pytest_package_module_imports():
    tests = sorted(
        (BACKEND_ROOT / "tests").rglob("test_*.py")
    )

    return collect_package_module_imports(
        read_text(path) for path in tests if path.is_file()
    )


def is_likely_covered(path: Path, coverage_text: str) -> bool:
    relative_path = path.relative_to(ROOT).as_posix()
    module_path = app_module_path(path)
    if module_path == "app.mintrud_scan_inventory_cli":
        return has_module_execution(module_path)

    return (
        relative_path in coverage_text
        or path.name in coverage_text
        or f"from {module_path} import" in coverage_text
        or f"import {module_path}" in coverage_text
        or module_path in pytest_package_module_imports()
        or has_explicit_coverage_hint(relative_path, coverage_text)
    )


def main() -> None:
    coverage_text = collect_coverage_text()
    backend_diagnostics = get_backend_smoke_guard_diagnostics(coverage_text)

    if backend_diagnostics["missingScriptFiles"]:
        print("Required backend smoke/guard scripts are missing:")
        for item in backend_diagnostics["missingScriptFiles"]:
            print(f" - {item}")

        raise SystemExit(1)

    uncovered = []
    allowed = []

    for path in collect_backend_files():
        relative_path = path.relative_to(ROOT).as_posix()

        if relative_path in ALLOW_UNCOVERED:
            allowed.append(relative_path)
            continue

        if not is_likely_covered(path, coverage_text):
            uncovered.append(relative_path)

    if uncovered:
        print("Backend files without likely pytest/smoke/check coverage:")
        for item in uncovered:
            print(f" - {item}")

        if allowed:
            print("\nAllowed uncovered backend infrastructure/bootstrap files:")
            for item in allowed:
                print(f" - {item}")

        raise SystemExit(1)

    print("backend pytest/smoke/check coverage guard passed")
    print(
        "backend smoke/guard diagnostics passed: "
        f"scripts={backend_diagnostics['requiredScriptsTotal']}, "
        f"guard_scripts={backend_diagnostics['guardScriptsTotal']}, "
        f"smoke_scripts={backend_diagnostics['smokeScriptsTotal']}, "
        f"backend_files={backend_diagnostics['backendFilesTotal']}, "
        f"explicit_hints={backend_diagnostics['explicitHintsTotal']}, "
        f"explicit_hint_hits={backend_diagnostics['explicitHintHitsTotal']}"
    )

    if allowed:
        print("Allowed uncovered backend infrastructure/bootstrap files:")
        for item in allowed:
            print(f" - {item}")


if __name__ == "__main__":
    main()
