# PyInstaller recipe for "Cloud9Music.app". Run build_app.sh rather than this directly:
# it prepares build/stage/ (yt-dlp as plain files, ffmpeg, deno) and the icon first.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH)
STAGE = ROOT / "build" / "stage"
import os  # noqa: E402
import sys  # noqa: E402
sys.path.insert(0, str(ROOT))
from version import APP_VERSION  # noqa: E402  (shown in Finder → Get Info)
# Essentia (audio analysis for BPM / key / energy) has native libraries; collect all of it.
ess_datas, ess_bins, ess_hidden = collect_all("essentia")
# rekordbox's encrypted library: pyrekordbox (key + helpers) and the SQLCipher driver
rb_datas, rb_bins, rb_hidden = collect_all("pyrekordbox")
sc_datas, sc_bins, sc_hidden = collect_all("sqlcipher3")
# Stems: the separation engine (PyTorch + Demucs; its model file ships in models/)
dm_datas, dm_bins, dm_hidden = collect_all("demucs")
# Set ID: song recognition (its fingerprinting is a native library)
sz_datas, sz_bins, sz_hidden = collect_all("shazamio")
szc_datas, szc_bins, szc_hidden = collect_all("shazamio_core")
# Explicit-lyric check: Whisper (faster-whisper on CTranslate2; its model is downloaded on first use)
fw_datas, fw_bins, fw_hidden = collect_all("faster_whisper")
ct_datas, ct_bins, ct_hidden = collect_all("ctranslate2")
tk_datas, tk_bins, tk_hidden = collect_all("tokenizers")

a = Analysis(
    [str(ROOT / "desktop.py")],
    pathex=[str(ROOT)],
    # Analyse every yt-dlp module so all of its dependencies (requests, sqlite3 for browser
    # cookies, Cryptodome, websockets, ...) are bundled.
    hiddenimports=collect_submodules("yt_dlp") + collect_submodules("yt_dlp_ejs") + collect_submodules("libsync") + [
        "brotli", "certifi", "mutagen", "Cryptodome", "requests", "urllib3", "websockets",
        "sqlite3", "compileall", "webview.platforms.cocoa", "analysis", "rekordbox", "setbuilder", "filefinder", "version", "energy_model",
        "beatgrid", "gridjobs", "analyze_tab", "macapp", "commands", "structure", "structure_models", "waveform", "grid_models", "pacing", "rbsend",
        "mediain", "stems", "setid", "soundmatch", "streamlinks", "history", "genres", "genresound", "hotcues", "downloader", "faults", "serato", "seratotags", "synctab", "beta", "crashes", "appupdate", "backup", "ratetest", "lyrics", "huggingface_hub", "torch", "yaml", "safetensors", "aiohttp", "aiohttp_retry",
    ] + ess_hidden + rb_hidden + sc_hidden + dm_hidden + sz_hidden + szc_hidden + fw_hidden + ct_hidden + tk_hidden,
    datas=[(str(ROOT / "static"), "static"), (str(STAGE / "pylib"), "pylib"), (str(ROOT / "models"), "models")]
          + ess_datas + rb_datas + sc_datas + dm_datas + sz_datas + szc_datas + fw_datas + ct_datas + tk_datas,
    binaries=[(str(STAGE / "bin" / "ffmpeg"), "bin"), (str(STAGE / "bin" / "deno"), "bin")] + ess_bins + rb_bins + sc_bins
             + dm_bins + sz_bins + szc_bins + fw_bins + ct_bins + tk_bins,
    # not used, and large: keep them out of the app
    excludes=["av", "torchvision", "torchaudio", "tensorboard", "matplotlib", "IPython", "jupyter", "pandas", "sympy.testing", "PIL"],
    noarchive=False,
)

# yt-dlp itself ships as plain files in pylib/ (not inside the frozen archive), so that a newer
# version downloaded by updater.py can take its place without rebuilding the app.
def _is_ytdlp(name: str) -> bool:
    return name.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")

a.pure = [x for x in a.pure if not _is_ytdlp(x[0])]
a.datas = [x for x in a.datas if not x[0].replace("\\", "/").split("/")[0] in ("yt_dlp", "yt_dlp_ejs")]

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Cloud9Music",
          console=False, argv_emulation=False, target_arch="arm64", codesign_identity=None)
coll = COLLECT(exe, a.binaries, a.datas, name="Cloud9Music")
app = BUNDLE(
    coll,
    name="Cloud9Music.app",
    icon=str(ROOT / "build" / "icon.icns"),
    bundle_identifier=os.environ.get("C9_APP_ID", "local.cloud9music.app"),   # signing/release.sh sets the public one
    info_plist={
        "CFBundleDisplayName": "Cloud9Music",
        "CFBundleShortVersionString": APP_VERSION,
        "CFBundleVersion": APP_VERSION,
        "NSHumanReadableCopyright": "Copyright © 2026 TheCloudOfficial. Free software under the GNU AGPL 3.0.",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "15.0",   # what Essentia is built for
        "LSApplicationCategoryType": "public.app-category.music",
        # Finder's Open With, and songs dropped on the Dock icon. "Alternate": never takes over from your music player
        "CFBundleDocumentTypes": [{"CFBundleTypeName": "Song", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
                                   "LSItemContentTypes": ["public.audio"]}],
    },
)
