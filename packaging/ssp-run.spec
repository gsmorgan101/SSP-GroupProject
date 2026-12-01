from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata


root = Path(SPECPATH).resolve().parent
hidden_imports = [
    "transformers.pipelines",
    *collect_submodules("transformers.models.auto"),
    *collect_submodules("transformers.models.gemma"),
    *collect_submodules("transformers.models.gemma3"),
    *collect_submodules("huggingface_hub"),
]

analysis = Analysis(
    [str(root / "packaging" / "ssp_run.py")],
    pathex=[str(root / "src")],
    datas=copy_metadata("transformers") + copy_metadata("torch"),
    hiddenimports=hidden_imports,
)
pyz = PYZ(analysis.pure)
binary = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name="ssp-run", console=True)
bundle = COLLECT(binary, analysis.binaries, analysis.datas, name="ssp-run")
