# ELI v3's commands

Everything that can be typed, in one place, from ELI's own folder unless noted. Installing is in
[installation.md](installation.md); each script on its own in
`first time Installation/ELI_SCRIPT_REFERENCE.md`. From source the commands start with `./eli.sh` or
`.venv/bin/python -m eli`; an installed app reads the same options (`./ELI_v3-*.AppImage --license`,
`ELI.exe --license`).

## Starting ELI

```bash
./scripts/eli_launch.sh                 # the window
./scripts/eli_launch.sh serve           # the server and web page, for this computer
./scripts/eli_launch.sh serve --lan     # the same for your home network
./scripts/eli_launch.sh both --lan      # the server and the window
./eli.sh                                # the window, nothing else
.venv/bin/python -m eli --headless      # in the terminal: /status, /mode, /reset, /help, /quit
```

```bash
./scripts/eli_serve.sh                          # http://127.0.0.1:8081/
./scripts/eli_serve.sh --lan --https            # prints a link with a token, and a QR code
./scripts/eli_serve.sh --port 9000 --token SECRET
```

## Options of `eli`

| Option | What it does |
|---|---|
| `--headless` | runs in the terminal, without a window |
| `--setup` | opens the window with the model set-up first |
| `--start-trial` | starts the 7-day trial |
| `--activate-key KEY [--force]` | enters a licence key; `--force` replaces another one |
| `--license-status`, `--deactivate-license` | shows the state of the licence; takes it off this computer |
| `--license` | prints the licence ELI comes under |
| `--mcp-server`, `--mcp-config [--allow-control]` | serves ELI to other programs over MCP; prints the entry to paste into theirs |
| `--trust-agent FILE [--force]` | trusts an agent file you wrote |
| `--bundles`, `--bundle ID`, `--choose`, `--no-bundles` | ELI's other applications: lists them, opens one, asks which, does not ask |
| `--help` | this list. An option ELI does not know starts nothing |

## Models and voice

```bash
.venv/bin/python -m eli.core.model_download --list | --auto | --choose | --aux
.venv/bin/python -m eli.runtime.voice_assets
```

`--list` shows what there is, `--auto` fetches the recommended chat model and the embedder, `--choose` asks, and `--aux`
fetches the embedder alone. `python3 scripts/restore_github_asset_files.py --from-dir FOLDER` puts models and voices back
from files you kept.

## Looking after an installation

```bash
bash eli_diagnose.sh                          # how messages are read, and ELI's actions
python3 scripts/eli_env.py hardware           # what this computer has, as ELI reads it
.venv/bin/python -m eli.tools.mic_diag        # what each microphone hears
.venv/bin/python -m eli.core.init_data        # makes the databases that are missing
bash scripts/install_eli_command.sh           # the eli-v3 command; --name gives it another name
bash scripts/install_desktop_apps.sh          # the entries in the applications menu
bash run_tests.sh                             # ELI's tests
```

If the shell still starts an older `eli-v3` after a new installation: `hash -r`.

`scripts/eli_env.py` looks after the Python ELI runs on. Any Python can run it, because it is needed when ELI's own does
not start; the installers and launchers use it.

| `python3 scripts/eli_env.py …` | What it does |
|---|---|
| `status`, `repair` | whether `.venv` works; points it at the Python it was made with, where that is still there |
| `verify [--strict]` | whether everything ELI needs is installed, and fits together |
| `pick`, `newest`, `versions`, `fetch` | the Python to install with, the newest and all that ELI runs on; fetches one |
| `create`, `install-each ROOT FILE`, `extras ROOT` | makes `.venv`; installs a list one package at a time, naming what failed; lists ELI's extras |
| `torch ROOT [BUILD]` | PyTorch for the card, tried on it, or the build named |
| `llama ROOT [--cpu-only] [--build]` | the engine: ELI's ready-made one for this computer, or with `--build` compiled here |

## Making a release

GitHub makes the releases: [../docs/RELEASE_PIPELINE.md](../docs/RELEASE_PIPELINE.md). By hand:

```bash
bash build_packages.sh wheel appimage windows-lean     # any of its targets
bash scripts/package_desktop_app.sh                    # the Linux source package
bash scripts/package_eli_release.sh                    # wheel and sdist
```

### Installer branding

The setup wizard carries the ELI icon on every page. Three separate slots feed from the
one source icon, and they are not interchangeable:

| Slot | File | Where it shows |
|---|---|---|
| `SetupIconFile` | `packaging/desktop/Eli_Icon.ico` | the `Setup.exe` file icon itself |
| `WizardImageFile` | `packaging/desktop/wizard_large*.bmp` | the welcome and finish pages |
| `WizardSmallImageFile` | `packaging/desktop/wizard_small*.bmp` | the header of every other page |

Inno Setup accepts **only 24-bit BMP** for the two wizard slots — it rejects `.png` and
`.ico`, and mis-renders a BMP that carries an alpha channel — so they cannot simply be
the app icon and are generated from it instead:

```bash
python3 packaging/desktop/generate_wizard_images.py   # regenerate after changing the icon
```

The second file in each `installer.iss` list is the high-DPI variant; Inno picks by the
user's display scaling. Desktop and Start-menu shortcuts take their icon from the
executable, which PyInstaller embeds via `ELI.spec`, so they need no separate entry.

The blueprint PDFs in this directory carry the same mark on their title page, applied by
`scripts/generate_blueprint_pdfs.sh`.

## The licence

ELI v3 is proprietary software under the ELI End User Licence Agreement (`COMMERCIAL_EULA.md`, with `LICENSE`). Its source can
be read by anyone; that gives no licence. A purchased licence or a trial lets you use ELI on the computers it covers and change
it for your own use there (§3.4), not pass it on, host it for others or sell it. Every download holds the same terms, with
`NOTICE`, `THIRD_PARTY_NOTICES.md`, `THIRD_PARTY_LICENSES/` (each component's own licence, listed in `INDEX.md`) and
`models/MODEL_LICENSES.md`. The source of the LGPL and GPL parts is in each release as
`ELI_v3-<version>-gpl-sources.tar.gz`.

## Taking ELI out

ELI v3 keeps the program and your data apart, so removing it is more than deleting one folder.

**Easiest:** the **Uninstall ELI** entry in the app menu (Linux) or the Start Menu (Windows). It
removes ELI v3's own menu entries, shortcuts and command — never another ELI version's — and then
offers to delete your data.

**By hand:**

1. **The program** — the AppImage file, the folder you extracted or cloned, or the package
   (`sudo apt remove eli-v3`; up to 3.0.171 the package was named `eli-mkxi`). Removing or
   purging the package leaves your data where it is.
2. **Your data and settings** — conversations, memories, voice profile, models and licence
   activation live in ELI v3's per-user folder: `~/.local/share/ELI_v3` (Linux),
   `%LOCALAPPDATA%\ELI_v3` (Windows), `~/Library/Application Support/ELI_v3` (macOS). A source
   checkout keeps them inside the checkout instead (`artifacts/`, `config/`, `models/`) and uses
   the per-user folder only for its server-port and bundle records.
3. **The cache** — `~/.cache/ELI_v3` (AppImage and .deb).
4. **Menu entries and command** — `~/.local/share/applications/eli-v3*.desktop`,
   `~/.local/bin/eli-v3` and `~/.local/bin/eli-v3-run`.
5. **The licence key** — run `eli --deactivate-license` first: it takes ELI v3's key out of the
   folder every ELI product reads (`~/.config/eli-keys`) and leaves the other products' keys there.

Never delete another ELI version's folder (such as `ELI_v2`): it holds that product's own data.

---

*© 2026 Jason Fitzgibbon Bridgeman (GitHub: ShadowESC95). Questions: clearbuild.tech@proton.me*
