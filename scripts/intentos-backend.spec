# PyInstaller recipe for the execution engine: pyinstaller scripts/intentos-backend.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / "scripts" / "backend_entry.py")],
    pathex=[str(root)],
    datas=[(str(root / "backend" / "database" / "migrations"), "backend/database/migrations")]
    + collect_data_files("tzdata") + collect_data_files("docx") + collect_data_files("pptx") + collect_data_files("playwright"),
    hiddenimports=collect_submodules("backend") + collect_submodules("keyring.backends") + collect_submodules("uvicorn") + collect_submodules("tzdata"),
    excludes=["tkinter", "pytest", "reportlab", "matplotlib", "IPython"],
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="intentos-backend", console=True, upx=False)
COLLECT(exe, a.binaries, a.datas, name="intentos-backend", upx=False)
