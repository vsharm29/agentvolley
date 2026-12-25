#!/usr/bin/env bash
# Builds the package for Windows, with the widget inside: windows-wheel.sh path/to/agentvolley-widget.exe
set -euo pipefail
mkdir -p src/agentvolley/bin windows-wheel dist
cp "$1" src/agentvolley/bin/agentvolley-widget.exe
python -m pip install --quiet build wheel
python -m build --wheel --outdir windows-wheel
python -m wheel tags --remove --platform-tag win_amd64 windows-wheel/*.whl
python - <<'PY'
import glob, zipfile
(path,) = glob.glob("windows-wheel/*-py3-none-win_amd64.whl")
assert "agentvolley/bin/agentvolley-widget.exe" in zipfile.ZipFile(path).namelist(), "the widget is missing"
PY
mv windows-wheel/*.whl dist/
rm -r windows-wheel src/agentvolley/bin build
