# Changelog

## 1.0.11

- The daily systemd user timer is off by default. `status` and `scan` (including the bar poll, opening the panel, and Refresh) no longer write, reload, enable, or disable units. Enable it with `omarchy-rebuild install` or the panel's "Enable daily scan"; remove it with `omarchy-rebuild uninstall` or "Disable daily scan". `timer-status` reports whether the timer is enabled. A timer enabled by an earlier version stays enabled until uninstall.

## 1.0.10

- Exported `rebuild.sh` checks at run time that it is still at the path recorded at export, that every ancestor from `/` is a real directory owned by the exporting user or root and not group- or world-writable unless sticky, and that the script is a regular file owned by that user and not group- or world-writable. The README notes these checks.

## 1.0.9

- Export advertises the path of the opened private directory (bound with a no-follow walk so it still names that inode) rather than concatenating the original `export_dir` string. README shell instructions quote those paths with `shlex.quote`.

## 1.0.8

- Export writes into a new owner-only subdirectory (`omarchy-rebuild-<timestamp>-<random>/`, mode `0700`) and refuses a parent that is group- or world-writable without the sticky bit, or owned by someone else. The generated README names the full script path and tells you to `ls -ld` before running it. Recipe cache and status directories are verified owner-only `0700`.

## 1.0.7

- Shell comments (hostname, scanned_at, version, channel, checkout path, theme, plugin notes) strip control characters, stay on one `# ` line, and take hostname/version from live or validated values.
- Package names, plugin ids, themes, channels, and git remotes are validated on scan and on cache rebuild. Invalid items are skipped with a comment instead of copied onto the command line or forcing a rescan loop.
- Git remotes allow only http(s)/ssh/git/scp-style URLs; `ext::`, `file:`, leading `-`, and `https://host:badport` are rejected without raising.
- Plugin git lookups require a valid id whose resolved path stays inside the plugins directory.
- systemd user units quote `Environment=` / `ExecStart=`, omit an invalid `OMARCHY_PATH`, put system PATH first, add hardening directives, and validate `OnCalendar` with `systemd-analyze calendar`. `ensure_timer` enables the timer only when a unit file changed or `is-enabled` fails.
- Export requires an absolute destination, creates it `0700`, and refuses a world-writable directory without the sticky bit.
- JSON cache/config files larger than 5 MB, or that fail to parse, are refused. `run()` decodes with `errors="replace"` and treats `OSError` as empty output.

## 1.0.6

- Copy and Export rebuild `rebuild.sh` from validated item fields (plugin id, cleaned remote, packages) through `shell_join`. A legacy cache that still stores an unquoted command is never copied as-is; if it cannot be rebuilt, those actions rescan instead.

## 1.0.5

- Generated `rebuild.sh` quotes every argument (`shlex.quote`), so a plugin git remote with `;`, `$()`, or spaces cannot run as extra shell commands.

## 1.0.4

- Daily full scan at 04:00 via a systemd user timer (`Persistent=true`, ~10 minute random delay). Opening the widget or the bar status poll writes and enables the units. Override with `"schedule"` in `~/.config/omarchy-rebuild/config.json`.

## 1.0.3

- ISO baseline is the live channel's `install/*.packages` (packaged `/usr/share/omarchy` only if that tree has none). A hand-reinstalled Nautilus after the folio migration is an extra.
- Extra package rows show the pacman description, origin (Arch vs AUR/local), and version instead of repeating "extra package".

## 1.0.2

- `status` (the bar startup poll) now locks leftover recipe/cache directories and files to owner-only and rewrites any stored Git userinfo, so an upgrade no longer leaves world-readable secrets until the next scan.

## 1.0.1

- Export writes each file through an `O_EXCL` temp in the destination directory and an atomic rename, so a preplanted dest symlink is replaced instead of followed.
- Plugin git remotes come from `git config --get remote.origin.url` (no `url.insteadOf` expansion). HTTP(S) userinfo/tokens are stripped before they are written to the recipe.
- Recipe directories are `0700`; `manifest.json` / `status.json` are `0600`; `rebuild.sh` is `0700`.
