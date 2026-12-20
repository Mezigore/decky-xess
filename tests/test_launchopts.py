import pytest

from decky_xess import launchopts as lo

MAIN_ICD = "/home/david/mesa-main-c3d4571/share/vulkan/icd.d/intel_icd.x86_64.json"
PLAGUE = ("VK_DRIVER_FILES=%s intel_storage_cache_policy_wt=false "
          "VKD3D_SHADER_QUIRKS=Z:/home/david/.local/share/atlas/plague-tale-vkd3d-quirks.txt %%command%% -FastLaunch"
          % MAIN_ICD)
CYBERPUNK = ("VK_DRIVER_FILES=%s XMX_STOCK_ICD=%s XESS=latest /home/david/xess-xmx-linux-20261219/xmx-stock.sh "
             "%%command%% --launcher-skip -skipStartScreen" % (MAIN_ICD, MAIN_ICD))


def test_plague_tale():
    env = lo.environment(PLAGUE)
    assert env == {"VK_DRIVER_FILES": MAIN_ICD, "intel_storage_cache_policy_wt": "false",
                   "VKD3D_SHADER_QUIRKS": "Z:/home/david/.local/share/atlas/plague-tale-vkd3d-quirks.txt"}
    assert lo.programs(PLAGUE) == []
    assert lo.find_xmx_script(PLAGUE) is None
    p = lo.parse(PLAGUE)
    assert p.words[p.command].text == "%command%" and p.problems == []
    assert p.words[-1].value == "-FastLaunch"


def test_cyberpunk_manual_route():
    env = lo.environment(CYBERPUNK)
    assert env["VK_DRIVER_FILES"] == env["XMX_STOCK_ICD"] == MAIN_ICD
    assert env["XESS"] == "latest"
    assert lo.find_xmx_script(CYBERPUNK) == "/home/david/xess-xmx-linux-20261219/xmx-stock.sh"
    assert not lo.has_wrapper(CYBERPUNK)


@pytest.mark.parametrize("s", ["", "-novid -dx12", "   ", "VK_DRIVER_FILES=/x.json -dx12"])
def test_without_command(s):
    # without %command% Steam appends the whole string to the game's arguments: no variables
    assert lo.environment(s) == {}
    assert lo.programs(s) == []
    assert lo.parse(s).command is None


def test_quotes_and_escapes():
    s = ("VK_DRIVER_FILES=\"/opt/my mesa/icd.json\" A='x y' B=c\\ d C=\"q\\\"q\" "
         "gamemoderun %command% \"-arg with space\"")
    env = lo.environment(s)
    assert env == {"VK_DRIVER_FILES": "/opt/my mesa/icd.json", "A": "x y", "B": "c d", "C": 'q"q'}
    assert lo.programs(s) == ["gamemoderun"]


def test_assignments_only_in_command_position():
    s = "A=1 gamemoderun B=2 %command%"
    assert lo.environment(s) == {"A": "1"}
    assert lo.programs(s) == ["gamemoderun", "B=2"]
    assert lo.environment("env -u X C=3 %command%") == {"C": "3"}
    assert lo.environment("true ; D=4 %command%") == {"D": "4"}


def test_last_assignment_wins():
    assert lo.environment("A=1 A=2 %command%") == {"A": "2"}


def test_home_expansion():
    s = "VK_DRIVER_FILES=~/mesa/icd.json:$HOME/b.json:${HOME}/c.json Q='~/lit' %command%"
    env = lo.environment(s, home="/home/d")
    assert env["VK_DRIVER_FILES"] == "/home/d/mesa/icd.json:/home/d/b.json:/home/d/c.json"
    assert env["Q"] == "~/lit"


@pytest.mark.parametrize("s,problem", [
    ("A='open %command%", "unterminated ' quote"),
    ('A="open %command%', 'unterminated " quote'),
    ("%command% %command%", "more than once"),
    ("bash -c 'x %command%'", "longer word"),
])
def test_problems(s, problem):
    assert any(problem in p for p in lo.parse(s).problems)


def test_word_spans_are_exact():
    s = "  A=1\tB='2 3'  %command%  x "
    for w in lo.parse(s).words:
        assert s[w.start:w.end] == w.text
