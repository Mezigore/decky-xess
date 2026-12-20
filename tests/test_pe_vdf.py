import os

import pytest

from decky_xess import pe, vdf
from pe_builder import build_pe, write_pe


@pytest.mark.parametrize("pe32", [False, True])
def test_file_and_product_version(tmp_path, pe32):
    p = tmp_path / "libxess.dll"
    p.write_bytes(build_pe("2.0.1.41", "2.0.1.0", pe32=pe32))
    assert pe.versions(str(p)) == ("2.0.1.41", "2.0.1.0")
    assert pe.file_version(str(p)) == "2.0.1.41"


def test_version_found_when_the_tree_walk_cannot_follow(tmp_path):
    p = tmp_path / "odd.dll"
    p.write_bytes(build_pe("1.2.0.13", named_type=True))
    assert pe.file_version(str(p)) == "1.2.0.13"


def test_large_numbers(tmp_path):
    p = tmp_path / "x.dll"
    write_pe(str(p), "65535.65535.65535.65535")
    assert pe.file_version(str(p)) == "65535.65535.65535.65535"


@pytest.mark.parametrize("content", [b"", b"MZ", b"not a dll at all", b"MZ" + b"\0" * 58 + b"\xff\xff\xff\x7f"])
def test_not_a_pe(tmp_path, content):
    p = tmp_path / "bad.dll"
    p.write_bytes(content)
    assert pe.versions(str(p)) is None


def test_no_resources_and_missing_file(tmp_path):
    p = tmp_path / "plain.dll"
    p.write_bytes(build_pe(None))
    assert pe.versions(str(p)) is None
    assert pe.versions(str(tmp_path / "nothing.dll")) is None


def test_truncated_resource_section(tmp_path):
    data = build_pe("1.0.0.1")
    p = tmp_path / "cut.dll"
    p.write_bytes(data[:0x400 + 40])
    assert pe.versions(str(p)) is None


def test_version_compare():
    assert pe.older_than("2.0.1.41", "2.0.2.68") is True
    assert pe.older_than("2.0.2.68", "2.0.2.68") is False
    assert pe.older_than("2.1.0.0", "2.0.2.68") is False
    assert pe.older_than("1.3.0.0", "2.0.2.68") is True
    assert pe.older_than(None, "2.0.2.68") is None
    assert pe.older_than("x.y", "2.0.2.68") is None


def test_vdf_nested_escapes_comments_conditions():
    text = '''// header comment
"AppState"
{
    "appid"   "1091500"
    "name"    "Say \\"hi\\" \\\\ there"
    "flag"    "1" [$WIN32]
    Unquoted  value
    "UserConfig" { "language" "english" }
}
'''
    d = vdf.loads(text)
    assert vdf.get(d, "appstate", "APPID") == "1091500"
    assert vdf.get(d, "AppState", "name") == 'Say "hi" \\ there'
    assert vdf.get(d, "AppState", "flag") == "1"
    assert vdf.get(d, "AppState", "Unquoted") == "value"
    assert vdf.get(d, "AppState", "UserConfig", "language") == "english"
    assert vdf.get(d, "AppState", "missing", "x") is None


@pytest.mark.parametrize("text", ['"a" }', '"a"', '"a" "unterminated', '{ "a" "b" }'])
def test_vdf_errors(text):
    with pytest.raises(vdf.VdfError):
        vdf.loads(text)


def test_vdf_missing_final_brace_is_tolerated():
    assert vdf.loads('"a" { "b" "c"') == {"a": {"b": "c"}}


def test_vdf_load_file_missing(tmp_path):
    assert vdf.load_file(os.path.join(str(tmp_path), "none.vdf")) is None
