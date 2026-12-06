"""Idempotently register Step 43 in backend/app/main.py, with a backup."""
import ast
from pathlib import Path
from shutil import copy2

IMPORT_LINE = "from app.api.real_gp_catalog import router as real_gp_router"
REGISTER_LINE = "app.include_router(real_gp_router)"


def install(path: Path) -> str:
    original = path.read_text(encoding="utf-8")
    ast.parse(original, filename=str(path))
    if IMPORT_LINE in original and REGISTER_LINE in original:
        return "already_registered"
    has_app = any(
        isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "app" for t in n.targets)
        for n in ast.parse(original).body
    )
    if not has_app:
        raise RuntimeError("No module-level app assignment found. Register the Step 43 router manually in app/main.py.")
    backup = path.with_name("main.py.pre_step43_backup")
    if not backup.exists():
        copy2(path, backup)
    additions = []
    if IMPORT_LINE not in original:
        additions.append(IMPORT_LINE)
    if REGISTER_LINE not in original:
        additions.append(REGISTER_LINE)
    updated = original.rstrip() + "\n\n# Step 43: cached real GP catalogue, separate from synthetic event analysis.\n" + "\n".join(additions) + "\n"
    ast.parse(updated, filename=str(path))
    path.write_text(updated, encoding="utf-8")
    return "registered"


if __name__ == "__main__":
    main = Path(__file__).resolve().parent / "app" / "main.py"
    print("STEP 43 API ROUTER:", install(main))
