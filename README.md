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
- **Export recipe** — copies the recipe into a new owner-only folder under `export_dir` if you set one
- **Refresh** — scan again
- **Enable daily scan** / **Disable daily scan** — opt in or out of the background timer
- **Open recipe folder** — `~/.config/omarchy-rebuild/`

Right-click the icon to scan without opening the panel.

The daily timer is **off by default**. Opening the panel, Refresh, and the
bar's status poll do not write, reload, enable, or disable systemd units.
To run a full scan every day at **04:00**
(`Persistent=true`, so a missed night runs after you log in), use the panel's
**Enable daily scan** or:

```bash
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild install
```

A timer that an earlier version enabled stays enabled until you disable it
with **Disable daily scan** or `omarchy-rebuild uninstall`. To change the hour:

```json
{
  "export_dir": "/mnt/backup/omarchy/rebuild",
  "schedule": "*-*-* 04:00:00"
}
```

Then run `omarchy-rebuild install` again so the units pick up the new schedule.

Written files (owner-only: directory `0700`, JSON `0600`, script `0700`):

```
~/.config/omarchy-rebuild/manifest.json
~/.config/omarchy-rebuild/rebuild.sh
```

Export creates a new `0700` subdirectory (`omarchy-rebuild-<timestamp>-<random>/`)
and writes through an `O_EXCL` temp plus rename, so a planted dest symlink is
not followed or reused. The parent `export_dir` must already exist, be owned by
you or root, and must not be group- or world-writable unless it has the sticky
bit (as `/tmp` does). Git remotes in the recipe have URL userinfo
stripped, are read without `url.insteadOf` expansion, and are quoted as a
single shell argument in `rebuild.sh`. Copy and Export rebuild that script
from plugin ids, cleaned remotes, and package names rather than reusing a
stored command string. Invalid cache entries are skipped (with a comment) rather
than copied onto the command line. Opening the widget or
the bar's status poll also tightens leftover world-readable files from older
versions and redacts credentials already stored in them.

That file is `~/.config/omarchy-rebuild/config.json`. `export_dir` is optional;
you can also set `OMARCHY_REBUILD_EXPORT_DIR`.

### Command line

The CLI lives inside the plugin, not on `PATH`:

```bash
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild scan
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild install
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild uninstall
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild timer-status
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild copy
~/.config/omarchy/plugins/ricardo.rebuild/bin/omarchy-rebuild export
```

`timer-status` (and `timer-status --json`) reports whether the daily timer is
enabled. `uninstall` runs `systemctl --user disable --now omarchy-rebuild.timer`,
removes the user unit files if they exist, and reloads systemd. It is safe to
run when nothing is installed.

## Security notes

This plugin never calls `sudo`. The string `"sudo"` in `CORE_SKIP` is a package
name to leave off the extras list (the ISO already installs it).

It runs:

- `pacman` and `expac` to list installed packages
- `git config --get remote.origin.url` for third-party plugin remotes
- `omarchy` (`channel`, `version`, `theme`, `plugin list`)
- `systemctl --user` for the optional daily scan timer (`install`, `uninstall`, and a read-only `is-enabled` check on status)
- `systemd-analyze calendar` to check a custom timer schedule
- `wl-copy` to copy the recipe
- `xdg-open` to open the recipe folder

What is validated before it is written:

- package names, plugin ids (no `/` or `..`), theme and channel names
- git remotes (http(s), ssh, git, or scp-style `user@host:path` only)
- plugin checkout paths (must stay inside the plugins directory)
- systemd unit values (`Environment=`, `ExecStart=`, `OnCalendar=`)
- export destination (absolute; parent owned by you or root; not group- or world-writable unless sticky; files go in a new `0700` subdirectory whose advertised path is bound to that directory and quoted in README shell commands)
- JSON cache/config size and structure

Shell comments are always a single `# ` line with control characters stripped.
Invalid items are skipped instead of interpolated into `rebuild.sh`.

## License

MIT. See [LICENSE](LICENSE).
