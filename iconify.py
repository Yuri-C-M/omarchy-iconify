#!/usr/bin/python3
"""Give every app without one an icon in Omarchy's Papercraft style.

Traces each app's own logo into an SVG template in the user's papercraft set, so
Omarchy colours it with every theme. Hand-made icons are never overwritten.
`iconify.py --remove` takes everything it made back out.
"""
import configparser, fcntl, functools, hashlib, heapq, io, json, os, re, shutil, stat, subprocess, sys, tempfile, time
from pathlib import Path

HOME = Path.home()
DATA = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share"))
SET = HOME / ".config/omarchy/icons/papercraft"
BUILTIN = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy")) / "icons/papercraft"
MARK = "<!-- made by yuri-c-m.iconify -->"
KEY = "X-Iconify-Original"
SIZE = 256
# Limits on what a background scan will read or decode.
MAX_LAUNCHER = 512 * 1024
MAX_ARTWORK = 8 * 1024 * 1024
MAX_PIXELS = 2048 * 2048
MAX_LAUNCHERS = 4000  # per scan, across all folders
MAX_ICON_FILES = 200_000
MAX_NAME = 200
MAX_MEMORY = 1024 * 1024 * 1024  # for the SVG renderer
# What this plugin created or edited, with a hash of what it wrote.
RECORD = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "iconify/launchers.json"
# Editing launchers is opt-in: this file's existence is the consent.
CONSENT = HOME / ".config/omarchy/iconify-edit-launchers"
SKIPPED = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "iconify-skipped.json"
APP_DIRS = [DATA / "applications", Path("/usr/local/share/applications"), Path("/usr/share/applications"),
            Path("/var/lib/flatpak/exports/share/applications"), DATA / "flatpak/exports/share/applications"]
ICON_ROOTS = [DATA / "icons", Path("/usr/local/share/icons"), Path("/usr/share/icons"),
              Path("/var/lib/flatpak/exports/share/icons"), DATA / "flatpak/exports/share/icons",
              Path("/usr/share/pixmaps")]


def read_bounded(path, limit):
    """A regular file's bytes, refusing anything larger than limit."""
    # Non-blocking, so a pipe posing as a file cannot hang the scan.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("not a regular file")
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"larger than {limit} bytes")
    return data


def write_atomic(path, data, mode=0o644, new=False):
    """Replace path in one step. A symlink there is replaced, never written through.

    With new=True the path must not exist yet.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".iconify-")
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if new:
            os.link(temporary, path)  # fails if something is already there
        else:
            os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def records():
    try:
        found = json.loads(read_bounded(RECORD, MAX_ARTWORK))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def save_records(found):
    write_atomic(RECORD, json.dumps(found, indent=1).encode(), 0o600)


def editable(path):
    """Only a plain file that really sits inside the user's launcher folder."""
    folder = (DATA / "applications").resolve()
    return not path.is_symlink() and path.is_file() and path.parent.resolve().is_relative_to(folder)


def safe_name(icon):
    """Icon names become filenames, so no separators or leading dots."""
    return re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._+ -]{0,200}", icon) is not None


def launcher_paths():
    """Up to MAX_LAUNCHERS launcher paths, the user's folder first."""
    seen = set()
    for folder in APP_DIRS:
        # Keeps only as many paths as there is room for, however many exist.
        fresh = (path for path in folder.glob("**/*.desktop") if path.name not in seen)
        for path in heapq.nsmallest(MAX_LAUNCHERS - len(seen), fresh):
            if path.name not in seen:
                seen.add(path.name)
                yield path
        if len(seen) >= MAX_LAUNCHERS:
            print(f"more than {MAX_LAUNCHERS} launchers, skipping the rest", file=sys.stderr)
            return


def read_entry(path):
    """(icon, name) of a visible app, or None. The parsed file is not kept."""
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    try:
        parser.read_string(read_bounded(path, MAX_LAUNCHER).decode("utf-8"))
        entry = parser["Desktop Entry"]
    except Exception:
        return None
    icon = entry.get("Icon")
    if entry.get("NoDisplay") == "true" or entry.get("Hidden") == "true" or not icon:
        return None
    if len(icon) > 4096 or not (icon.startswith("/") or safe_name(icon)):
        return None
    return icon, entry.get("Name", path.stem)[:MAX_NAME]


def entries():
    """One launcher at a time: (path, icon, name)."""
    for path in launcher_paths():
        found = read_entry(path)
        if found:
            yield (path, *found)


@functools.cache
def artwork():
    """Every icon file by name, from one walk of the icon folders."""
    index, count = {}, 0
    for rank, root in enumerate(ICON_ROOTS):
        for folder, _, files in os.walk(root):
            for file in files:
                name, _, ext = file.rpartition(".")
                if ext in ("svg", "png") and count < MAX_ICON_FILES:
                    count += 1
                    index.setdefault(name, []).append((rank, ext, os.path.join(folder, file)))
    return index


def source(icon):
    """The app's own artwork: the SVG, else the largest PNG, never our own."""
    if icon.startswith("/"):
        return Path(icon) if Path(icon).is_file() else None
    found = []
    for rank, ext, path in artwork().get(icon, ()):
        if "symbolic" in path or os.path.islink(path) and ".local/state/omarchy" in os.readlink(path):
            continue
        size = re.search(r"/(\d+)x\d+", path)
        weight = 10000 if ext == "svg" else int(size.group(1)) if size else 1
        found.append((weight, -rank, path))
    return Path(max(found)[2]) if found else None


def limit_renderer():
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY, MAX_MEMORY))
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))


def load(path):
    from PIL import Image
    data = read_bounded(path, MAX_ARTWORK)
    if path.suffix == ".svg":
        data = subprocess.run(["rsvg-convert", "-w", "512", "-h", "512", "-a"], input=data,
                              capture_output=True, check=True, timeout=20, preexec_fn=limit_renderer).stdout
    image = Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"])
    # The size comes from the header; check it before any pixels are decoded.
    if image.width * image.height > MAX_PIXELS:
        raise ValueError(f"image is {image.width}x{image.height}, too large")
    image = image.convert("RGBA")
    box = image.getchannel("A").point(lambda a: 255 if a > 40 else 0).getbbox()
    if not box:
        return None
    image = image.crop(box)
    scale = SIZE / max(image.size)
    image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
    canvas = Image.new("RGBA", (SIZE + 4, SIZE + 4))
    canvas.paste(image, ((SIZE + 4 - image.width) // 2, (SIZE + 4 - image.height) // 2))
    return canvas


def simplify(points, tolerance):
    if len(points) < 3:
        return points
    (ax, ay), (bx, by) = points[0], points[-1]
    length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
    dx, dy = bx - ax, by - ay
    worst, index = -1.0, 1
    for i in range(1, len(points) - 1):
        x, y = points[i]
        # Twice the triangle's area; for a closed run, the squared distance.
        far = abs(dx * (ay - y) - (ax - x) * dy) if length else (x - ax) ** 2 + (y - ay) ** 2
        if far > worst:
            worst, index = far, i
    worst = worst / length if length else worst ** 0.5
    if worst <= tolerance:
        return [points[0], points[-1]]
    return simplify(points[:index + 1], tolerance)[:-1] + simplify(points[index:], tolerance)


def trace(pixels, width):
    """Outline a set of pixel indexes as one SVG path (fill with evenodd)."""
    edges = {}
    for i in pixels:
        x, y = i % width, i // width
        for near, start, end in ((i - width, (x, y), (x + 1, y)), (i + 1, (x + 1, y), (x + 1, y + 1)),
                                 (i + width, (x + 1, y + 1), (x, y + 1)), (i - 1, (x, y + 1), (x, y))):
            if near not in pixels:
                edges.setdefault(start, []).append(end)
    path = []
    for first in list(edges):
        while first in edges:  # two outlines can start at the same corner
            point = first
            loop = [first]
            while point in edges:
                following = edges[point].pop()
                if not edges[point]:
                    del edges[point]
                point = following
                loop.append(point)
                if point == first:
                    break
            if len(loop) < 12:  # specks
                continue
            half = len(loop) // 2
            line = simplify(loop[:half + 1], 1.1)[:-1] + simplify(loop[half:], 1.1)[:-1]
            path.append("M" + "L".join(f"{x} {y}" for x, y in line) + "Z")
    return "".join(path)


def light(colour):
    r, g, b = colour
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def apart(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def layers(image):
    from PIL import Image
    """Silhouette, and the few flat colours inside it mapped to theme roles."""
    data = list(image.get_flattened_data())
    solid = {i for i, p in enumerate(data) if p[3] > 128}
    flat = Image.new("RGB", (len(solid), 1))
    order = sorted(solid)
    flat.putdata([data[i][:3] for i in order])
    reduced = flat.quantize(6, method=Image.Quantize.MEDIANCUT)
    palette = reduced.getpalette()
    groups = []  # [colour, pixels], near-identical shades merged
    for index in range(6):
        pixels = {order[n] for n, v in enumerate(reduced.get_flattened_data()) if v == index}
        if not pixels:
            continue
        colour = tuple(palette[index * 3:index * 3 + 3])
        match = next((g for g in groups if apart(g[0], colour) < 70), None)
        if match:
            match[1] |= pixels
        else:
            groups.append([colour, pixels])
    groups.sort(key=lambda g: -len(g[1]))
    base = light(groups[0][0])
    saturated = max(groups[0][0]) - min(groups[0][0]) > 60
    base_role = "url(#main)" if saturated or 0.25 <= base <= 0.75 else "{{ icon_paper }}" if base > 0.75 else "{{ icon_body }}"
    result = []
    for colour, pixels in groups[1:]:
        if len(pixels) < len(solid) * 0.015:
            continue
        shade = light(colour)
        if base_role == "url(#main)":
            role = "{{ icon_paper }}" if shade > base + 0.2 else "{{ icon_shadow }}" if shade < base - 0.2 else "{{ icon_ink }}"
        else:
            colourful = max(colour) - min(colour) > 60
            role = "url(#main)" if colourful or abs(shade - base) > 0.4 else "{{ icon_ink }}"
        result.append((role, trace(pixels, image.width)))
    return trace(solid, image.width), base_role, result


def template(name, image):
    outline, base, parts = layers(image)
    edge = ' stroke="{{ icon_edge }}" stroke-width="2"' if base == "{{ icon_body }}" else ""
    safe = "".join(c for c in name.replace("&", "and")[:200] if c.isprintable() and c not in "<>{}")
    body = "".join(f'      <path d="{d}" fill="{role}" fill-rule="evenodd"/>\n' for role, d in parts if d)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  {MARK}
  <title>{safe}</title>
  <defs>
    <linearGradient id="main" x1="0" y1="0" x2="1" y2="1">
      <stop stop-color="{{{{ icon_main }}}}"/>
      <stop offset="1" stop-color="{{{{ icon_main_end }}}}"/>
    </linearGradient>
  </defs>
  <g transform="translate(256 256) scale(1.2) translate(-256 -256)">
    <g transform="translate(256 256) scale(1.33) translate(-130 -130)">
      <path d="{outline}" fill="{{{{ icon_shadow }}}}" fill-rule="evenodd" transform="translate(0 6)"/>
      <path d="{outline}" fill="{base}" fill-rule="evenodd"{edge}/>
{body}    </g>
  </g>
</svg>
"""


def iconify_name(icon):
    stem = re.sub(r"[^a-z0-9]+", "-", Path(icon).stem.lower()).strip("-")[:80]
    return f"iconify-{stem}-{hashlib.sha1(icon.encode()).hexdigest()[:6]}"


def rename(path, icon, image):
    """An entry naming a file can't be overridden by name, so give it one."""
    name = iconify_name(icon)
    copy = not path.is_relative_to(DATA)
    target = DATA / "applications" / path.name if copy else path
    if not copy and not editable(path):
        raise ValueError("launcher is a symlink or outside the launcher folder, left alone")
    text = read_bounded(path, MAX_LAUNCHER).decode("utf-8")
    text = re.sub(r"(?m)^Icon=.*$", lambda _: f"Icon={name}\n{KEY}={icon}", text, count=1)
    if copy:
        text = text.replace("[Desktop Entry]", "[Desktop Entry]\nX-Iconify-Copy=true", 1)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.parent.resolve().is_relative_to((DATA / "applications").resolve()):
            raise ValueError("launcher folder leads elsewhere")
    # The original under the new name, for when the Original icon set is picked.
    png = io.BytesIO()
    image.crop((2, 2, SIZE + 2, SIZE + 2)).save(png, "PNG")
    write_atomic(DATA / "icons/hicolor/256x256/apps" / f"{name}.png", png.getvalue())
    data = text.encode("utf-8")
    mode = 0o644 if copy else stat.S_IMODE(path.stat().st_mode)
    write_atomic(target, data, mode, new=copy)
    found = records()
    found[str(target)] = {"sha256": digest(data), "copy": copy, "source": str(path), "icon": icon}
    save_records(found)
    return name


def restore(path, found):
    """Undo one launcher. Only a copy we made and nobody changed is deleted."""
    if not editable(path):
        return
    data = read_bounded(path, MAX_LAUNCHER)
    record = found.get(str(path))
    if record and record["copy"] and digest(data) == record["sha256"]:
        path.unlink()
        return
    text = data.decode("utf-8")
    original = re.search(rf"(?m)^{KEY}=(.*)$", text)
    # The name is derived from the original, which shows we wrote this pair.
    if not original or not re.search(rf"(?m)^Icon={re.escape(iconify_name(original.group(1)))}$", text):
        return
    text = re.sub(r"(?m)^Icon=.*$", lambda _: "Icon=" + original.group(1), text, count=1)
    text = re.sub(rf"(?m)^({KEY}|X-Iconify-Copy)=.*\n?", "", text)
    write_atomic(path, text.encode("utf-8"), stat.S_IMODE(path.stat().st_mode))


def remove():
    found = records()
    for path in (DATA / "applications").glob("**/*.desktop"):
        try:
            restore(path, found)
        except (OSError, ValueError) as error:
            print(f"left alone: {path} ({error})")
    RECORD.unlink(missing_ok=True)
    for path in SET.glob("*.svg.tpl"):
        try:
            lines = read_bounded(path, MAX_ARTWORK).decode("utf-8").splitlines()
        except (OSError, ValueError):
            continue
        if len(lines) > 1 and lines[1].strip() == MARK:
            path.unlink()
    for path in (DATA / "icons/hicolor/256x256/apps").glob("iconify-*.png"):
        if re.fullmatch(r"iconify-[a-z0-9-]*-[0-9a-f]{6}\.png", path.name):
            path.unlink()


def publish(names):
    """Colour only these icons and put them beside the ones already drawn.

    Does for a few icons what omarchy-theme-set-icons does for the whole set,
    under the same lock. Theme and icon set changes still go through Omarchy.
    """
    current = HOME / ".local/state/omarchy/current"
    links = DATA / "icons/hicolor/scalable/apps"
    with open(current / ".icons.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        chosen = subprocess.run(["omarchy-icons-current", "--id"], capture_output=True, text=True, check=True)
        if chosen.stdout.strip() != "papercraft":
            return
        with tempfile.TemporaryDirectory(dir=current) as scratch:
            templates, out = Path(scratch, "set"), Path(scratch, "out")
            templates.mkdir()
            out.mkdir()
            for name in names:
                shutil.copy(SET / f"{name}.svg.tpl", templates)
            subprocess.run(["omarchy-theme-set-templates", "--icons", str(current / "theme"),
                            str(out), str(templates)], check=True)
            (current / "icons").mkdir(exist_ok=True)
            links.mkdir(parents=True, exist_ok=True)
            for drawn in out.glob("*.svg"):
                icon = current / "icons" / drawn.name
                drawn.replace(icon)
                link = links / drawn.name
                if not link.exists():  # an icon of the user's own stays
                    link.unlink(missing_ok=True)
                    link.symlink_to(icon)
        # The shell redraws when this changes: "<drawn>\t<links changed>".
        now = time.time_ns() // 1000
        (current / "icons.revision").write_text(f"{now}\t{now}\n")


def prune():
    """Drop launcher copies whose app has since been uninstalled.

    Only with consent, and only a file recorded as ours and unchanged since.
    """
    if not CONSENT.exists():
        return
    found = records()
    gone = [key for key, record in found.items() if record["copy"] and not Path(record["source"]).exists()]
    for key in gone:
        path = Path(key)
        try:
            if editable(path) and digest(read_bounded(path, MAX_LAUNCHER)) == found[key]["sha256"]:
                path.unlink()
        except (OSError, ValueError):
            pass
        del found[key]
    if gone:
        save_records(found)


def main():
    if "--remove" in sys.argv:
        remove()
        SKIPPED.unlink(missing_ok=True)
        subprocess.run(["omarchy-theme-set-icons"], check=True)
        return
    SET.mkdir(parents=True, exist_ok=True)
    prune()
    have = {p.name.split(".svg")[0] for folder in (BUILTIN, SET) for p in folder.glob("*.svg*")}
    try:
        skipped = json.loads(read_bounded(SKIPPED, MAX_ARTWORK))
    except (OSError, ValueError):
        skipped = {}
    made, names, failed, done, still = [], [], [], set(), {}
    for path, icon, title in entries():
        if icon in have or icon in done:
            # A second entry sharing a file icon still needs pointing at it.
            continue
        try:
            stamp = path.stat().st_mtime_ns
            if skipped.get(str(path)) == [icon, stamp]:
                still[str(path)] = [icon, stamp]
                continue
            art = source(icon)
            image = load(art) if art else None
            if image is None:
                failed.append(title)
                still[str(path)] = [icon, stamp]
                continue
            if icon.startswith("/") and not CONSENT.exists():
                continue
            name = rename(path, icon, image) if icon.startswith("/") else icon
            if name not in have:
                write_atomic(SET / f"{name}.svg.tpl", template(title, image).encode("utf-8"))
                made.append(title)
                names.append(name)
            if not icon.startswith("/"):
                done.add(icon)
        except Exception as error:
            failed.append(f"{title} ({str(error)[:MAX_NAME]})")
    if still != skipped:
        write_atomic(SKIPPED, json.dumps(still).encode())
    if made:
        publish(names)
        print(f"drew {len(made)}: {', '.join(made)}")
    if failed:
        print(f"no usable artwork: {', '.join(failed)}")


if __name__ == "__main__":
    main()
