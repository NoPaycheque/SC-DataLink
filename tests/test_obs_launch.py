"""Finding and starting OBS (clips.find_obs_installs / pick_obs / launch_obs): every copy on the PC is found, the
regular install comes before Steam's, the one picked in Settings wins, and OBS starts in its own bin folder."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import clips
from app.osinfo import IS_WINDOWS


def make_obs(root: Path) -> Path:
    exe = root / "bin" / "64bit" / "obs64.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    return exe


@unittest.skipUnless(IS_WINDOWS, "OBS launching is Windows only")
class ObsLaunchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.steam_exe = make_obs(t / "Steam" / "steamapps" / "common" / "OBS Studio")
        self.regular_exe = make_obs(t / "PF" / "obs-studio")
        self.patches = [mock.patch.dict(os.environ, {"ProgramFiles": str(t / "PF"), "ProgramW6432": "",
                                                     "ProgramFiles(x86)": "", "LOCALAPPDATA": ""}),
                        mock.patch.object(clips, "_steam_libraries", return_value=[t / "Steam"]),
                        # the registry points at the Steam copy (as on the owner's PC) - and repeats it
                        mock.patch.object(clips, "_reg_values", return_value=[self.steam_exe.parents[2], self.steam_exe])]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_regular_install_first_steam_found_too(self):
        found = clips.find_obs_installs()
        self.assertEqual([(Path(i["path"]), i["steam"]) for i in found],
                         [(self.regular_exe, False), (self.steam_exe, True)])
        self.assertEqual(clips.pick_obs(), self.regular_exe)
        self.assertEqual(clips.pick_obs(str(self.steam_exe)), self.steam_exe)          # picked in Settings
        self.assertEqual(clips.pick_obs(r"C:\gone\obs64.exe"), self.regular_exe)       # picked one was removed

    def test_started_in_its_own_folder_minimised(self):
        with mock.patch.object(clips, "obs_running", return_value=False), \
                mock.patch("subprocess.Popen") as popen:
            r = clips.launch_obs(str(self.steam_exe))
        self.assertTrue(r["ok"])
        args, kw = popen.call_args
        self.assertEqual(args[0], [str(self.steam_exe), "--minimize-to-tray", "--disable-shutdown-check"])
        self.assertEqual(kw["cwd"], str(self.steam_exe.parent))   # OBS won't start from another folder

    def test_not_started_twice(self):
        with mock.patch.object(clips, "obs_running", return_value=True), mock.patch("subprocess.Popen") as popen:
            self.assertTrue(clips.launch_obs()["already"])
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
