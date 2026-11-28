# -*- mode: python ; coding: utf-8 -*-


from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files, collect_all

# движок распознавания речи: библиотеки и данные faster-whisper/ctranslate2
stt_binaries = (collect_dynamic_libs("ctranslate2")
                + collect_dynamic_libs("onnxruntime")
                + collect_dynamic_libs("av")
                + collect_dynamic_libs("tokenizers")
                + collect_dynamic_libs("torch")
                + collect_dynamic_libs("torchaudio")
                + collect_dynamic_libs("sentencepiece")
                + collect_dynamic_libs("soundfile"))
# GigaAM-движок: torch/torchaudio + вендоренный пакет gigaam + их данные
gigaam_datas, gigaam_binaries, gigaam_hidden = [], [], []
for _pkg in ("torch", "torchaudio", "gigaam", "hydra", "omegaconf",
             "sentencepiece", "soundfile"):
    _d, _b, _h = collect_all(_pkg)
    gigaam_datas += _d
    gigaam_binaries += _b
    gigaam_hidden += _h
stt_datas = (collect_data_files("faster_whisper")
             + collect_data_files("huggingface_hub")
             + gigaam_datas)

a = Analysis(
    ['C:/GiVideo/src/app.py'],
    pathex=[],
    binaries=[('C:/GiVideo/tools/ffmpeg.exe', '.')] + stt_binaries,
    datas=[('C:/GiVideo/assets/icon.ico', 'assets'), ('C:/GiVideo/assets/ca_extras.pem', 'assets')] + stt_datas,
    hiddenimports=['faster_whisper', 'ctranslate2', 'onnxruntime', 'av',
                   'tokenizers', 'huggingface_hub'] + gigaam_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='givideo',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=['ctranslate2.dll', 'onnxruntime.dll', 'onnxruntime_providers*.dll',
                 'avcodec-*.dll', 'avformat-*.dll', 'avutil-*.dll', 'swresample-*.dll',
                 'swscale-*.dll', 'avdevice-*.dll', 'avfilter-*.dll'],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:/GiVideo/assets/icon.ico'],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=['ctranslate2.dll', 'onnxruntime.dll', 'onnxruntime_providers*.dll',
                 'avcodec-*.dll', 'avformat-*.dll', 'avutil-*.dll', 'swresample-*.dll',
                 'swscale-*.dll', 'avdevice-*.dll', 'avfilter-*.dll'],
    name='givideo',
)
