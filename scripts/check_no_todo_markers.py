from __future__ import annotations

import ast
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()

SCAN_DIRS = [
    ROOT / "backend" / "app",
    ROOT / "frontend" / "src",
    ROOT / "scripts",
]

EXCLUDE_PARTS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "build",
}

SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".yml", ".yaml", ".ps1", ".md"}

PATTERNS = [
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bFIXME\b", re.IGNORECASE),
    re.compile(r"\bXXX\b", re.IGNORECASE),
    re.compile(r"\bHACK\b", re.IGNORECASE),
    re.compile(r"\bNotImplemented(?:Error)?\b"),
    re.compile(r"\bstub\b", re.IGNORECASE),
    re.compile(r"заглушк", re.IGNORECASE),
    re.compile(r"не\s+реализован", re.IGNORECASE),
    re.compile(r"not\s+implemented", re.IGNORECASE),
]


def should_skip(path: Path) -> bool:
    if any(part in EXCLUDE_PARTS for part in path.parts):
        return True

    if path.suffix not in SUFFIXES:
        return True

    return False


def permitted_closed_competition_note(path, line_no, line, lines):
    if path.relative_to(ROOT).as_posix() != "backend/app/api/v1/competition.py":
        return False

    if line.strip() != "# Trusted administrative approval source is not implemented.":
        return False

    tree = ast.parse("\n".join(lines))

    def closed_function(name, expected):
        nodes = [
            n for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name == name
        ]
        if len(nodes) != 1:
            return None

        node = nodes[0]

        if (
            len(node.body) != 1
            or not isinstance(node.body[0], ast.Return)
            or not isinstance(node.body[0].value, ast.Constant)
            or node.body[0].value.value is not expected
            or node.decorator_list
        ):
            return None

        return node

    approval = closed_function("_is_consent_revision_approved", False)
    submission = closed_function("_approved_submission_consent", None)

    if approval is None or submission is None:
        return False

    if line_no != approval.lineno + 1:
        return False

    gate = ROOT / "frontend/src/api/competitionActivation.mjs"

    if gate.read_text(encoding="utf-8").splitlines() != [
        "// Source-controlled release gate. Never derive this from query/localStorage/JWT.",
        "export const COMPETITION_CABINET_ENABLED = false;",
    ]:
        return False

    print("DEFERRED_COMPETITION_CONSENT_GATE=CLOSED")
    return True


def permitted_finalizer_scope_note(path, line_no, line, lines):
    # Recognize the precise module boundary description, not arbitrary comments.
    if path.relative_to(ROOT).as_posix() not in {
        "backend/app/services/competition_package_finalization.py",
        "backend/app/services/competition_package_finalization_preview.py",
    } or line_no != 9:
        return False
    if line.strip() != "separate components and are not implemented by this module.":
        return False
    tree = ast.parse("\n".join(lines))
    expected = (
        "Source-only contest package finalization candidate.\n\n"
        "Requires an authenticated, freshly locked Workspace transaction.\n"
        "The caller owns commit/rollback and must not hold that transaction\n"
        "during network upload, scanning, conversion or file hashing.\n\n"
        "Never construct VerifiedPublication from HTTP request fields.\n"
        "The actual trusted validator and publication coordinator are\n"
        "separate components and are not implemented by this module.\n"
    )
    return bool(tree.body and isinstance(tree.body[0], ast.Expr)
        and tree.body[0].lineno == 1 and tree.body[0].end_lineno == 10
        and ast.get_docstring(tree, clean=False) == expected)


def main() -> None:
    matches: list[tuple[str, int, str]] = []

    for base in SCAN_DIRS:
        if not base.exists():
            continue

        for path in sorted(base.rglob("*"), key=lambda item: item.as_posix().lower()):
            if not path.is_file() or should_skip(path):
                continue

            if path.resolve() == SELF:
                continue

            text = path.read_text(encoding="utf-8", errors="ignore")
            lines = text.splitlines()

            for line_no, line in enumerate(lines, start=1):
                if any(pattern.search(line) for pattern in PATTERNS):
                    if permitted_closed_competition_note(path, line_no, line, lines):
                        continue
                    if permitted_finalizer_scope_note(path, line_no, line, lines):
                        continue
                    matches.append((path.relative_to(ROOT).as_posix(), line_no, line.strip()))

    if matches:
        print("Forbidden TODO/stub/not-implemented markers found:")
        for file_path, line_no, line in matches:
            print(f" - {file_path}:{line_no}: {line}")

        raise SystemExit(1)

    print("no TODO/stub/not-implemented markers guard passed")


if __name__ == "__main__":
    main()
