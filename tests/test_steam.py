import os
from contextlib import nullcontext
from itertools import chain, repeat

from decky_xess import gamefiles, steam
from pe_builder import write_pe


def test_libraries(tree):
    libs = steam.library_paths(tree.steam)
    assert libs == [tree.steam, tree.sdcard]   # the missing library is left out, Steam's own first


def test_find_steam_root(tree):
    assert steam.find_steam_root(tree.home) == os.path.realpath(tree.steam)
    assert steam.find_steam_root(os.path.join(tree.root, "nobody")) is None


def test_scan_games(tree):
    games = steam.scan_games(tree.steam)
    names = [g["name"] for g in games]
    # no Proton (toolmanifest.vdf), no redistributables, nothing without its folder
    assert names == ["A Plague Tale: Requiem", "Cyberpunk 2077", "Example Arena", "Subnautica"]
    by = {g["appid"]: g for g in games}
    assert by[1091500]["compatdata"] == tree.compatdata(1091500)
    assert by[9000001]["compatdata"] == tree.compatdata(9000001, sd=True)
    # a game on the SD card whose prefix Steam keeps in the internal library
    assert by[264710]["library"] == tree.sdcard
    assert by[264710]["compatdata"] == tree.compatdata(264710)
    p = by[1091500]["proton"]
    assert p == {"version": "11.0-100", "dir": tree.proton, "name": "Proton - Experimental"}


def test_compatdata_newest_wins(tree):
    # a second prefix of the same game in the other library, with a newer config_info
    other = tree.compatdata(1091500, sd=True)
    os.makedirs(os.path.join(other, "pfx"))
    with open(os.path.join(other, "config_info"), "w") as f:
        f.write("10.0-3\n/x/Proton 10.0/files/share/fonts/\n")
    old = os.path.join(tree.compatdata(1091500), "config_info")
    os.utime(old, (1000, 1000))
    libs = steam.library_paths(tree.steam)
    assert steam.find_compatdata(1091500, libs, tree.steam) == other
    assert steam.read_config_info(other) == {"version": "10.0-3", "dir": "/x/Proton 10.0", "name": "Proton 10.0"}


def test_find_game_opens_only_matching_manifests(tree, monkeypatch):
    expected = steam.scan_games(tree.steam)
    read = steam.read_manifest
    for game in expected:
        def matching(path):
            assert os.path.basename(path) == "appmanifest_%d.acf" % game["appid"]
            return read(path)
        monkeypatch.setattr(steam, "read_manifest", matching)
        assert steam.find_game(tree.steam, game["appid"]) == game


def test_config_info_broken(tree, tmp_path):
    assert steam.read_config_info(str(tmp_path)) is None
    (tmp_path / "config_info").write_text("only one line\n")
    assert steam.read_config_info(str(tmp_path)) is None


def test_compat_tool_mapping_and_protons(tree):
    m = steam.compat_tool_mapping(tree.steam)
    assert m == {"0": "proton_experimental", "1182900": "proton_10"}
    assert steam.protons(tree.steam) == [tree.proton]


def test_game_files(tree):
    cp = gamefiles.scan(os.path.join(tree.common, "Cyberpunk 2077"))
    got = {(d["family"], d["name"], d["version"]) for d in cp["dlls"]}
    assert got == {("xess", "libxess.dll", "2.0.1.41"), ("dlss", "nvngx_dlss.dll", "3.7.10.0"),
                   ("fsr", "amd_fidelityfx_dx12.dll", "1.0.1.0")}
    assert cp["dlls"][0]["path"].replace(os.sep, "/").startswith("bin/x64/")
    assert cp["anticheat"] == []
    pt = gamefiles.scan(os.path.join(tree.common, "APlagueTaleRequiem"))
    assert {d["name"]: d["version"] for d in pt["dlls"]} == {"nvngx_dlss.dll": "3.1.1.0",
                                                            "ffx_fsr2_api_x64.dll": "2.1.2.0"}


def test_anticheat_and_case(tree):
    arena = os.path.join(tree.sdcard, "steamapps", "common", "ExampleArena")
    write_pe(os.path.join(arena, "Old", "LIBXESS.DLL"), "1.1.0.0")
    r = gamefiles.scan(arena)
    assert [a["name"] for a in r["anticheat"]] == ["EasyAntiCheat"]
    assert gamefiles.oldest_version(r["dlls"], "libxess.dll") == "1.1.0.0"
    assert gamefiles.oldest_version(r["dlls"], "nvngx_dlss.dll") is None


def test_battleye_file_and_optiscaler(tmp_path):
    (tmp_path / "BEClient_x64.dll").write_bytes(b"x")
    (tmp_path / "OptiScaler.ini").write_text("[Upscalers]\n")
    r = gamefiles.scan(str(tmp_path), versions=False)
    assert [a["name"] for a in r["anticheat"]] == ["BattlEye"]
    assert r["optiscaler"] == ["OptiScaler.ini"]


def test_anticheat_scans_through_depth_sixteen(tmp_path):
    last = tmp_path / "a/b/c/d/e/f/g/h/i/j/k/l/m/n/o/p"
    last.mkdir(parents=True)
    assert not gamefiles.anticheat(str(tmp_path))
    (last / "BEClient.dll").touch()
    assert set(gamefiles.anticheat(str(tmp_path))) == {"BattlEye"}
    (last / "deeper").mkdir()
    assert "scan incomplete" in gamefiles.anticheat(str(tmp_path))


def test_anticheat_checks_the_millionth_entry_then_fails_closed(tmp_path, monkeypatch):
    # Repeat one directory entry rather than creating a million files on disk.
    (tmp_path / "asset").touch()
    (tmp_path / "BEClient.dll").touch()
    with os.scandir(tmp_path) as entries:
        files = {e.name: e for e in entries}
    listing = chain(repeat(files["asset"], 999_999), [files["BEClient.dll"], files["asset"]])
    monkeypatch.setattr(os, "scandir", lambda root: nullcontext(listing))
    assert set(gamefiles.anticheat(str(tmp_path))) == {"BattlEye", "scan incomplete"}
