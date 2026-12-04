# Changelog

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
