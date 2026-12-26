# PyInstaller spec - builds Lets Learn (Powered by Bavatini) for the current OS
# (Windows: dist/Lets Learn/, macOS: dist/Lets Learn.app)
# Run from the project root:  pyinstaller packaging/lets-learn.spec --noconfirm
import os
import sys
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

ROOT = os.path.abspath(os.getcwd())
datas, binaries, hiddenimports = [], [], []

for pkg in ("streamlit", "chromadb", "tiktoken", "tiktoken_ext", "edge_tts", "sentence_transformers",
            "langchain_text_splitters", "rank_bm25", "tabulate", "uvicorn", "kernels"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hiddenimports += h
    except Exception as exc:  # optional packages
        print("collect_all skipped", pkg, exc)

for dist in ("streamlit", "chromadb", "sentence-transformers", "transformers", "tokenizers", "huggingface-hub",
             "tqdm", "regex", "requests", "packaging", "filelock", "numpy", "safetensors", "pyyaml", "openai"):
    try:
        datas += copy_metadata(dist, recursive=False)
    except Exception:
        pass

# src/ subfolders may lack __init__.py (namespace packages), which collect_submodules skips -> list every module explicitly
for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "src")):
    if "__pycache__" in dirpath:
        continue
    rel = os.path.relpath(dirpath, ROOT).replace(os.sep, ".")
    for f in files:
        if f.endswith(".py"):
            hiddenimports.append(rel if f == "__init__.py" else f"{rel}.{f[:-3]}")
hiddenimports += ["tkinter", "PIL.ImageTk", "PIL._tkinter_finder", "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
                  "uvicorn.protocols.websockets.auto", "uvicorn.lifespan.on"]

# Application files (exclude local user uploads in data/dataset/records/)
datas += [
    (os.path.join(ROOT, "src", "frontend"), "src/frontend"),   # index.py, assets, styles
    (os.path.join(ROOT, ".streamlit"), ".streamlit"),
    (os.path.join(ROOT, "data", "dataset", "faq"), "data/dataset/faq"),
    (os.path.join(ROOT, "data", "dataset", "system"), "data/dataset/system"),
    (os.path.join(ROOT, "data", "prompts"), "data/prompts"),
]
hf_cache = os.path.join(ROOT, "build", "hf_cache")
if os.path.isdir(hf_cache):                                    # models pre-downloaded by prefetch_models.py
    datas.append((hf_cache, "hf_cache"))

icon = os.path.join(ROOT, "src", "frontend", "assets", "favicon_io", "android-chrome-512x512.png")
if not os.path.exists(icon):
    icon = os.path.join(ROOT, "src", "frontend", "assets", "bavatini-logo.png")

a = Analysis([os.path.join(ROOT, "desktop.py")], pathex=[ROOT], binaries=binaries, datas=datas,
             hiddenimports=hiddenimports, excludes=["pytest", "IPython", "matplotlib.tests"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Lets Learn", console=False, icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, name="Lets Learn", upx=False)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Lets Learn.app",
        icon=icon,
        bundle_identifier="com.bavatini.letslearn",
        info_plist={
            "CFBundleDisplayName": "Lets Learn",
            "CFBundleName": "Lets Learn",
            "CFBundleShortVersionString": "1.3.3",
            "NSHighResolutionCapable": True,
            "LSUIElement": False,
        },
    )
