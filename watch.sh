#!/bin/sh
# Prints a line when a launcher changes. Folders that appear later (the first
# Flatpak install, say) are picked up by restarting the watch.
list() {
  for d in /usr/share/applications /usr/local/share/applications "$HOME/.local/share/applications" \
           /var/lib/flatpak/exports/share/applications "$HOME/.local/share/flatpak/exports/share/applications"; do
    [ -d "$d" ] && printf '%s\n' "$d"
  done
}

watcher= nap=
trap 'kill $watcher $nap 2>/dev/null; exit' TERM INT HUP
trap 'kill $watcher $nap 2>/dev/null' EXIT

while :; do
  dirs=$(list)
  # One folder per line, none with spaces unless $HOME has them.
  oldifs=$IFS; IFS='
'
  inotifywait -m -r -q -e close_write,moved_to,create --include '[.]desktop$' $dirs &
  watcher=$!; IFS=$oldifs
  while [ "$(list)" = "$dirs" ] && kill -0 $watcher 2>/dev/null; do
    sleep 30 & nap=$!; wait $nap
  done
  kill $watcher 2>/dev/null; wait $watcher 2>/dev/null
  echo "folders changed"
done
