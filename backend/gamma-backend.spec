# PyInstaller spec for gamma-backend sidecar
# Run: pyinstaller gamma-backend.spec --clean
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files

block_cipher = None

# Collect SoapySDR C++ extension and its plugin directory
soapy_binaries = collect_dynamic_libs("SoapySDR")
soapy_data = collect_data_files("SoapySDR")

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=soapy_binaries,
    datas=soapy_data + [("mock", "mock")],
    hiddenimports=[
        "SoapySDR",
        "radiacode",
        "websockets",
        "websockets.asyncio",
        "websockets.asyncio.server",
        "numpy",
        "scipy.fft",
        "scipy.signal",
        "msgpack",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="gamma-backend",
    debug=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
)
