# Rebuild

A quiet Omarchy bar widget that lists what this machine has beyond a stock
ISO, and writes a script you can run on a fresh install.

It tracks:

- the Omarchy release channel (`stable`, `rc`, `edge`, `dev`)
- extras from the Install menu (`omarchy install …`)
- extra pacman packages (repo and AUR/local), with description and version
- third-party shell plugins that have a git remote

Stock packages come from the live channel's `install/*.packages` files
(`$OMARCHY_PATH`, then `/usr/share/omarchy` only if the live tree has none).
A package the current ISO dropped, then you installed by hand, is an extra.

It does **not** restore `/etc`, `/boot`, or home. Pair it with a volume backup
and a home backup.

![Rebuild panel](preview.png)

## Install

```bash
omarchy plugin add https://github.com/ricardozulian/omarchy-rebuild.git --enable
```

No extra packages. The scanner uses `pacman`, `omarchy`, and Python 3, all of
which ship with Omarchy. Copying the recipe uses `wl-copy` (already on the
system).

## Remove

```bash
omarchy plugin remove ricardo.rebuild
```

That removes the widget. Recipe files stay until you delete them:

```bash
rm -rf ~/.config/omarchy-rebuild ~/.local/state/omarchy-rebuild
```

## Usage

Click the wrench in the bar. The panel lists extras and can:

- **Copy rebuild script** — puts `rebuild.sh` on the clipboard
- **Export recipe** — copies the recipe to `export_dir` if you set one
- **Refresh** — scan again
- **Open recipe folder** — `~/.config/omarchy-rebuild/`

Right-click the icon to scan without opening the panel.

A systemd user timer runs a full scan every day at **04:00** (`Persistent=true`,
so a missed night runs after you log in). Opening the panel or the bar's
status poll writes and enables the units. To change the hour:

```json
{
  "export_dir": "/mnt/backup/omarchy/rebuild",
  "schedule": "*-*-* 04:00:00"
}
```

Then run `omarchy-rebuild install` (or Refresh).

Written files (owner-only: directory `0700`, JSON `0600`, script `0700`):

```
~/.config/omarchy-rebuild/manifest.json
~/.config/omarchy-rebuild/rebuild.sh
```

Export replaces a pre-existing destination name (including a planted symlink)
rather than writing through it. Git remotes in the recipe have URL userinfo
stripped, are read without `url.insteadOf` expansion, and are quoted as a
single shell argument in `rebuild.sh`. Copy and Export rebuild that script
from plugin ids, cleaned remotes, and package names rather than reusing a
stored command string; a cache entry that cannot be rebuilt triggers a rescan. Opening the widget or
the bar's status poll also tightens leftover world-readable files from older
versions and redacts credentials already stored in them.

That file is `~/.config/omarchy-rebuild/config.json`. `export_dir` is optional;
you can also set `OMARCHY_REBUILD_EXPORT_DIR`.

### Command line

The CLI lives inside the plugin, not on `PATH`:

```bash
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild scan
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild install
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild copy
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild export
```

## License

MIT. See [LICENSE](LICENSE).
