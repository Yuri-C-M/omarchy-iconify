# Iconify

A background service for the Omarchy shell that draws an icon for every installed app
that has none in the Papercraft icon set, so your launcher and dock look consistent.
It traces the app's own artwork into a theme-coloured template. No bar icon, no menu.

![Example output from made-up shapes](preview.png)

## Requirements

Omarchy with the Papercraft icon set selected, `python-pillow`, `librsvg` and `inotify-tools`.

## Install

    omarchy plugin add https://github.com/Yuri-C-M/omarchy-iconify.git --enable

## What it changes on your system

- Writes icon templates to `~/.config/omarchy/icons/papercraft/`. Existing icons are not overwritten.
- Writes drawn icons to `~/.local/state/omarchy/current/icons/` and links them into `~/.local/share/icons/`.
- **Only if you opt in** (below), for launchers whose `Icon=` is a file path, it changes that line (in a copy under
  `~/.local/share/applications/` for system launchers) and keeps the original in `X-Iconify-Original`.
- Watches your application folders with `inotifywait`. It makes no network requests.

## Optional: apps whose launcher points at an image file

Waydroid apps and some others can only get an icon if their launcher is edited. To allow that:

    touch ~/.config/omarchy/iconify-edit-launchers

## Safety limits

- Launchers over 512 KiB, artwork over 8 MiB and images over 2048x2048 pixels are skipped.
- Launchers are read one at a time, at most 4000 per scan.
- Launchers that are symlinks are never edited. Writes are atomic.
- Automatic cleanup needs the opt-in above, and deletes only a copy recorded in
  `~/.local/state/iconify/launchers.json` that has not been changed since.

## Remove

    omarchy plugin disable yuri-c-m.iconify
    /usr/bin/python3 ~/.config/omarchy/plugins/yuri-c-m.iconify/iconify.py --remove
    omarchy plugin remove yuri-c-m.iconify
    rm -f ~/.config/omarchy/iconify-edit-launchers

## Artwork and trademarks

No third-party artwork is included. Icons are generated on your machine from the artwork of
apps you installed; those logos remain the property of their owners, and the generated icons
are meant for your own desktop. Traces are automatic and detailed logos can come out rough.

MIT licensed. Not affiliated with or endorsed by Omarchy.
