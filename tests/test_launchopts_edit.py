import pytest

from decky_xess import launchopts as lo
from test_launchopts import CYBERPUNK, MAIN_ICD, PLAGUE

W = "/home/david/.local/share/decky-xess/bin/decky-xess-run"


def test_plague_tale_keeps_its_fixes():
    e = lo.apply(PLAGUE, W)
    assert e.options == (
        "VK_DRIVER_FILES=%s XMX_STOCK_ICD=%s intel_storage_cache_policy_wt=false "
        "VKD3D_SHADER_QUIRKS=Z:/home/david/.local/share/atlas/plague-tale-vkd3d-quirks.txt %s %%command%% -FastLaunch"
        % (MAIN_ICD, MAIN_ICD, W))
    assert e.added == ["XMX_STOCK_ICD=" + MAIN_ICD, W] and e.had_command and e.changed
    assert lo.remove(e.options, e.added) == PLAGUE
    assert lo.remove(e.options) == PLAGUE   # without the record: XMX_STOCK_ICD equal to VK_DRIVER_FILES
    assert lo.restore(e.options, e.options, PLAGUE, e.added) == PLAGUE


def test_cyberpunk_gets_the_measured_shape():
    orig = "VK_DRIVER_FILES=%s %%command%% --launcher-skip -skipStartScreen" % MAIN_ICD
    e = lo.apply(orig, W)
    assert e.options == ("VK_DRIVER_FILES=%s XMX_STOCK_ICD=%s %s %%command%% --launcher-skip -skipStartScreen"
                         % (MAIN_ICD, MAIN_ICD, W))
    env = lo.environment(e.options)
    assert env["VK_DRIVER_FILES"] == env["XMX_STOCK_ICD"] == MAIN_ICD
    assert lo.has_wrapper(e.options)


def test_refuses_the_hand_made_route():
    with pytest.raises(lo.EditError, match="xmx-stock.sh"):
        lo.apply(CYBERPUNK, W)


@pytest.mark.parametrize("orig", ["", "-novid -dx12", "  -novid  ", "VK_DRIVER_FILES=/x.json -dx12"])
def test_without_command(orig):
    e = lo.apply(orig, W)
    assert e.options == (W + " %command%" + (" " + orig if orig else ""))
    assert not e.had_command and e.added == [W]
    assert lo.environment(e.options) == {}   # the variables stay arguments of the game, as before
    assert lo.remove(e.options, e.added, had_command=False) == orig
    assert lo.restore(e.options, e.options, orig, e.added, False) == orig


def test_quotes_and_other_wrappers_kept_byte_for_byte():
    orig = "VK_DRIVER_FILES=\"/opt/my mesa/icd.json\"\tgamemoderun  %command% \"-arg with space\" 'x y'"
    e = lo.apply(orig, W)
    assert e.options == ("VK_DRIVER_FILES=\"/opt/my mesa/icd.json\" XMX_STOCK_ICD=\"/opt/my mesa/icd.json\"\t"
                         "gamemoderun  %s %%command%% \"-arg with space\" 'x y'" % W)
    assert lo.environment(e.options)["XMX_STOCK_ICD"] == "/opt/my mesa/icd.json"
    assert lo.remove(e.options, e.added) == orig


def test_wrapper_path_with_a_space_is_quoted():
    w = "/home/d d/.local/share/decky-xess/bin/decky-xess-run"
    e = lo.apply("%command%", w)
    assert e.options == "'%s' %%command%%" % w
    assert lo.has_wrapper(e.options)
    assert lo.remove(e.options) == "%command%"


def test_apply_twice_changes_nothing():
    e = lo.apply(PLAGUE, W)
    again = lo.apply(e.options, W)
    assert again.options == e.options and not again.changed and again.added == []


def test_user_edits_after_apply_survive():
    e = lo.apply(PLAGUE, W)
    edited = "MANGOHUD=1 " + e.options.replace("-FastLaunch", "-FastLaunch -windowed")
    assert lo.restore(edited, e.options, PLAGUE, e.added) == "MANGOHUD=1 " + PLAGUE + " -windowed"
    assert lo.restore("/other/decky-xess-run %command%", e.options, PLAGUE, e.added) == "/other/decky-xess-run %command%"


def test_only_the_intel_icds_for_xmx_stock_icd():
    orig = "VK_DRIVER_FILES=/r/radeon_icd.x86_64.json:/m/intel_icd.x86_64.json %command%"
    e = lo.apply(orig, W, stock_icd="/m/intel_icd.x86_64.json")
    assert "XMX_STOCK_ICD=/m/intel_icd.x86_64.json " in e.options
    assert lo.remove(e.options, e.added) == orig


def test_vk_icd_filenames_and_existing_stock_icd():
    e = lo.apply("VK_ICD_FILENAMES=/a.json %command%", W)
    assert e.options == "VK_ICD_FILENAMES=/a.json XMX_STOCK_ICD=/a.json %s %%command%%" % W
    mine = "VK_DRIVER_FILES=/a.json XMX_STOCK_ICD=/b.json %command%"
    e = lo.apply(mine, W)
    assert e.options == "VK_DRIVER_FILES=/a.json XMX_STOCK_ICD=/b.json %s %%command%%" % W
    assert lo.remove(e.options, e.added) == mine


def test_user_stock_icd_kept_when_recorded():
    mine = "VK_DRIVER_FILES=/a.json XMX_STOCK_ICD=/a.json %command%"
    e = lo.apply(mine, W)
    assert e.added == [W]
    assert lo.remove(e.options, e.added) == mine


def test_no_driver_variable_only_the_wrapper():
    e = lo.apply("PROTON_LOG=1 %command% -dx12", W)
    assert e.options == "PROTON_LOG=1 %s %%command%% -dx12" % W and e.added == [W]


@pytest.mark.parametrize("bad", ["A='x %command%", "%command% %command%", "bash -c 'run %command%'"])
def test_refuses_what_it_does_not_understand(bad):
    with pytest.raises(lo.EditError):
        lo.apply(bad, W)
    with pytest.raises(lo.EditError):
        lo.remove(bad)


SAMPLES = [
    "", "%command%", " %command% ", "\t%command%\n-x", PLAGUE, "A=1  B='2 3'   %command%   -y  ",
    "VK_DRIVER_FILES=~/m/intel_icd.x86_64.json %command%", "env VK_DRIVER_FILES=/x.json %command% -z",
    "VK_DRIVER_FILES=/a.json gamescope -w 1280 -- %command%", "-novid", "--launcher-skip   -skipStartScreen",
]


@pytest.mark.parametrize("orig", SAMPLES)
def test_round_trip(orig):
    e = lo.apply(orig, W)
    assert lo.remove(e.options, e.added, e.had_command) == orig
    assert lo.remove(e.options, None, e.had_command) == orig
