"""Run with: python3 -m unittest discover -s tests"""
import importlib.util, io, os, sys, tempfile, unittest
from pathlib import Path

from PIL import Image

SCRIPT = Path(__file__).resolve().parent.parent / "iconify.py"


class Safety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        os.environ.update(HOME=str(root / "home"), XDG_DATA_HOME=str(root / "home/data"),
                          XDG_STATE_HOME=str(root / "home/state"), XDG_CACHE_HOME=str(root / "home/cache"))
        spec = importlib.util.spec_from_file_location("iconify", SCRIPT)
        self.app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.app)
        self.root = root
        self.user = root / "home/data/applications"
        self.system = root / "system"
        self.user.mkdir(parents=True)
        self.system.mkdir()
        self.app.APP_DIRS = [self.user, self.system]
        self.icon = root / "art.png"
        Image.new("RGBA", (64, 64), (20, 90, 200, 255)).save(self.icon)

    def tearDown(self):
        self.temp.cleanup()

    def launcher(self, folder, name="a.desktop", icon=None):
        path = folder / name
        path.write_text(f"[Desktop Entry]\nType=Application\nName=A\nIcon={icon or self.icon}\n")
        return path

    def consent(self):
        self.app.CONSENT.parent.mkdir(parents=True, exist_ok=True)
        self.app.CONSENT.touch()

    def image(self):
        return self.app.load(self.icon)

    def test_oversized_launcher_is_skipped(self):
        path = self.launcher(self.user)
        with path.open("a") as handle:
            handle.write("#" * self.app.MAX_LAUNCHER)
        self.assertEqual(list(self.app.entries()), [])

    def test_oversized_artwork_is_refused_before_decoding(self):
        big = self.root / "big.png"
        Image.new("1", (5000, 5000)).save(big)
        with self.assertRaisesRegex(ValueError, "too large"):
            self.app.load(big)
        heavy = self.root / "heavy.png"
        heavy.write_bytes(b"0" * (self.app.MAX_ARTWORK + 1))
        with self.assertRaisesRegex(ValueError, "larger than"):
            self.app.load(heavy)

    def test_pipe_does_not_hang(self):
        os.mkfifo(self.root / "pipe")
        with self.assertRaises(ValueError):
            self.app.read_bounded(self.root / "pipe", 10)

    def test_path_like_icon_name_is_ignored(self):
        self.launcher(self.user, icon="../../evil")
        self.assertEqual(list(self.app.entries()), [])

    def test_launchers_are_read_one_at_a_time(self):
        for number in range(5):
            self.launcher(self.user, f"{number}.desktop")
        reads, real = [], self.app.read_bounded
        self.app.read_bounded = lambda path, limit: reads.append(path) or real(path, limit)
        scan = self.app.entries()
        next(scan)
        self.assertEqual(len(reads), 1)

    def test_launcher_count_is_capped(self):
        self.app.MAX_LAUNCHERS = 3
        for number in range(5):
            self.launcher(self.user, f"u{number}.desktop")
            self.launcher(self.system, f"s{number}.desktop")
        found = [path.name for path, _, _ in self.app.entries()]
        self.assertEqual(found, ["u0.desktop", "u1.desktop", "u2.desktop"])

    def test_symlinked_launcher_is_never_written(self):
        outside = self.launcher(self.root, "outside.desktop")
        before = outside.read_text()
        (self.user / "a.desktop").symlink_to(outside)
        with self.assertRaises(ValueError):
            self.app.rename(self.user / "a.desktop", str(self.icon), self.image())
        self.app.remove()
        self.assertEqual(outside.read_text(), before)

    def test_edit_and_restore(self):
        path = self.launcher(self.user)
        path.chmod(0o755)
        before = path.read_text()
        self.app.rename(path, str(self.icon), self.image())
        self.assertNotEqual(path.read_text(), before)
        self.assertEqual(path.stat().st_mode & 0o777, 0o755)
        self.app.remove()
        self.assertEqual(path.read_text(), before)
        self.assertEqual(list(self.user.glob(".iconify-*")), [])

    def test_interrupted_write_keeps_the_original(self):
        path = self.launcher(self.user)
        before = path.read_text()
        real = os.replace
        def fail(*args):
            raise OSError("interrupted")
        os.replace = fail
        try:
            with self.assertRaises(OSError):
                self.app.write_atomic(path, b"partial")
        finally:
            os.replace = real
        self.assertEqual(path.read_text(), before)

    def test_prune_leaves_a_users_marked_file(self):
        self.consent()
        mine = self.user / "mine.desktop"
        mine.write_text("[Desktop Entry]\nX-Iconify-Copy=true\nName=Mine\n")
        self.app.prune()
        self.app.remove()
        self.assertTrue(mine.exists())

    def test_prune_needs_consent_and_an_unchanged_copy(self):
        source = self.launcher(self.system)
        self.app.rename(source, str(self.icon), self.image())
        copy = self.user / "a.desktop"
        source.unlink()
        self.app.prune()
        self.assertTrue(copy.exists(), "no consent")
        self.consent()
        self.app.prune()
        self.assertFalse(copy.exists())

    def test_prune_keeps_a_copy_the_user_changed(self):
        self.consent()
        source = self.launcher(self.system)
        self.app.rename(source, str(self.icon), self.image())
        copy = self.user / "a.desktop"
        copy.write_text(copy.read_text() + "# mine\n")
        source.unlink()
        self.app.prune()
        self.assertTrue(copy.exists())


if __name__ == "__main__":
    unittest.main()
