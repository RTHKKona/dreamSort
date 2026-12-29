# Building dreamSort

Everything comes from pip; there is no Qt SDK to install. The result is a standalone executable in `dist/`.

## Repository layout

| Path | Contents |
| --- | --- |
| `dreamsort/` | Application package: `analyzers/` (Ryujinx + Recomp), `eden.py` overriding Eden's differences, `storage/`, `helpers/`, `ui/`, `workers/`. |
| `dreamSort.py` | Entry point. `python dreamSort.py` (or `python -m dreamsort`). |

## Step 1: System packages (Linux only)

Qt's xcb plugin links the whole xcb utility set, which minimal images leave out.

### Ubuntu / Debian

```bash
apt-get install libegl1 libgl1 libglib2.0-0 libdbus-1-3 libfontconfig1 libxkbcommon-x11 \
  libxcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
  libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 libxcb-xfixes0 \
  libxcb-xinerama0 libxcb-xkb1
```

### Fedora

```bash
dnf install mesa-libEGL libxkbcommon-x11 glib2 fontconfig
```

### Arch

```bash
pacman -S mesa xcb-util-cursor
```

## Step 2: Virtual environment

```bash
python3 -m venv venv --system-site-packages
source venv_name/bin/activate
```

## Step 3: Install Python libraries

```bash
pip install -r requirements.txt pyinstaller
# or
uv pip install -r requirements.txt pyinstaller
```

## Step 4: Compile the binary

`dreamSort.py` is the entry point; the application itself lives in `dreamsort/`.

Frozen builds must bundle the JSON theme data too (`--add-data "dreamsort/themes;dreamsort/themes"` on Windows, `:` on Linux). The build workflow includes it.

```bash
pyinstaller --onefile --windowed --noconfirm --icon="icon.ico" --add-data="icon.ico:." --add-data="icon.png:." dreamSort.py
```

On Windows, the `--add-data` separator is `;`:

```powershell
pyinstaller --onefile --windowed --noconfirm --icon="icon.ico" --add-data="icon.ico;." --add-data="icon.png;." dreamSort.py
```

Frozen builds include certifi's CA certificates alongside the system trust store; if `SSL_CERT_FILE` or `SSL_CERT_DIR` is set, that OpenSSL configuration is used instead.

`--onefile` unpacks the Qt libraries to a temp folder on every launch, which costs a second or two. Build with `--onedir` if startup latency matters more than shipping a single file. The Linux releases do that and pack the folder into an AppImage: see **Package (Linux)** in [build.yml](./.github/workflows/build.yml).

## Running from source

```bash
python dreamSort.py
# or
python -m dreamsort
# repair a stale drmsrt: handler (also runs without Qt loaded)
python -m dreamsort --register-protocol
```
