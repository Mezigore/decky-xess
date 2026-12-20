import os

import pytest

from decky_xess import driver, gpu, package

IDS = {0xB082: "xe3", 0x64A0: "xe2"}
XE3 = {"card": "card1", "vendor": 0x8086, "device": 0xB082}


def test_driver_list_precedence(tree):
    sess = {"VK_DRIVER_FILES": "/session/a.json:/session/b.json"}
    assert driver.driver_list("VK_DRIVER_FILES=/lo.json %command%", sess)["icds"] == ["/lo.json"]
    assert driver.driver_list("VK_ICD_FILENAMES=/old.json %command%", sess)["source"] == \
        "launch options (VK_ICD_FILENAMES)"
    assert driver.driver_list("XMX_STOCK_ICD=/s.json %command%", sess)["icds"] == ["/s.json"]
    d = driver.driver_list("%command% -x", sess)
    assert d["source"] == "session (VK_DRIVER_FILES)" and d["icds"] == ["/session/a.json", "/session/b.json"]
    d = driver.driver_list("VK_DRIVER_FILES=/x.json", {}, system_icd="/sys.json")   # no %command%: arguments
    assert d == {"source": "system", "variable": None, "icds": ["/sys.json"]}


def test_detect_system_driver_supported(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    drv = driver.detect("%command%", {}, system_icd=sysicd)
    assert drv["mesa"] == {"version": "26.3.2", "series": "26.3", "devel": False, "git": None}
    s = driver.layer_support(drv, XE3, IDS)
    assert s["ok"] is True and s["reason"] == "layer: supported (xe3, Mesa 26.3.2)" and "note" not in s


def test_detect_hand_built_main(tree):
    sysicd = tree.icd("intel_icd.x86_64.json", "usr/lib64/libvulkan_intel.so", "Mesa 26.3.2")
    main = tree.icd("intel_icd.x86_64.json", "mesa-main/lib64/libvulkan_intel.so",
                    "Mesa 27.0.0-devel (git-c3d4571baa)", where="mesa-main/icd.d")
    drv = driver.detect("VK_DRIVER_FILES=%s %%command%%" % main, {}, system_icd=sysicd)
    assert drv["source"] == "launch options (VK_DRIVER_FILES)"
    assert drv["mesa"] == {"version": "27.0.0-devel", "series": "27.0", "devel": True, "git": "c3d4571baa"}
    s = driver.layer_support(drv, XE3, IDS)
    assert s["ok"] is True and "development build" in s["note"]


def test_unsupported_mesa_says_why(tree):
    icd = tree.icd("intel_icd.x86_64.json", "old/libvulkan_intel.so", "Mesa 25.3.1")
    s = driver.layer_support(driver.detect("%command%", {}, system_icd=icd), XE3, IDS)
    assert s["ok"] is False
    assert s["reason"].startswith("XMX not available with Mesa 25.3.1")


def test_picks_the_64_bit_intel_icd_of_a_list(tree):
    rad = tree.icd("radeon_icd.x86_64.json", "lib/libvulkan_radeon.so", "Mesa 26.3.2")
    i32 = tree.icd("intel_icd.i686.json", "lib32/libvulkan_intel.so", "Mesa 26.1.2", arch="32")
    i64 = tree.icd("intel_icd.x86_64.json", "lib64/libvulkan_intel.so", "Mesa 26.1.2")
    drv = driver.detect("%command%", {"VK_DRIVER_FILES": ":".join([rad, i32, i64])})
    assert drv["icd"]["json"] == i64 and drv["intel_icds"] == [i32, i64]
    assert drv["source"] == "session (VK_DRIVER_FILES)"


@pytest.mark.parametrize("case", ["no_gpu", "not_listed", "no_list", "missing_json", "missing_lib", "hasvk",
                                  "no_intel", "no_version", "package_driver"])
def test_reasons(tree, case):
    good = tree.icd("intel_icd.x86_64.json", "lib64/libvulkan_intel.so", "Mesa 26.3.2")
    the_gpu, ids, opts, pkg = XE3, IDS, "%command%", None
    icd = good
    if case == "no_gpu":
        the_gpu = None
    elif case == "not_listed":
        the_gpu = dict(XE3, device=0x7D55)
    elif case == "no_list":
        ids = None
    elif case == "missing_json":
        icd = os.path.join(tree.root, "nowhere.json")
    elif case == "missing_lib":
        os.unlink(os.path.join(tree.root, "lib64/libvulkan_intel.so"))
    elif case == "hasvk":
        icd = tree.icd("intel_hasvk_icd.x86_64.json", "lib64/libvulkan_intel_hasvk.so", "Mesa 26.3.2")
    elif case == "no_intel":
        icd = tree.icd("radeon_icd.x86_64.json", "lib64/libvulkan_radeon.so", "Mesa 26.3.2")
    elif case == "no_version":
        with open(os.path.join(tree.root, "lib64/libvulkan_intel.so"), "wb") as f:
            f.write(b"\x7fELF no version here")
    elif case == "package_driver":
        pkg = os.path.join(tree.root, "pkg")
        icd = tree.icd("xmx.json", "pkg/lib/mesa-26.3.2/libvulkan_intel.so", "Mesa 26.3.2")
    drv = driver.detect(opts, {}, system_icd=icd, package_dir=pkg)
    s = driver.layer_support(drv, the_gpu, ids)
    expect = {
        "no_gpu": "no Intel GPU", "not_listed": "0x7d55 is not in the layer's list", "no_list": "not installed",
        "missing_json": "driver manifest missing", "missing_lib": "driver library missing",
        "hasvk": "hasvk", "no_intel": "no Intel driver", "no_version": "Mesa version", "package_driver": "patched",
    }[case]
    assert expect in s["reason"]
    assert s["ok"] is (None if case == "no_list" else False)


def test_relative_and_bare_library_paths(tree):
    d = os.path.join(tree.root, "rel")
    os.makedirs(os.path.join(d, "lib"))
    with open(os.path.join(d, "lib", "libvulkan_intel.so"), "wb") as f:
        f.write(b"Mesa 26.1.2\0")
    with open(os.path.join(d, "icd.json"), "w") as f:
        f.write('{"ICD": {"library_path": "./lib/libvulkan_intel.so"}}')
    info = driver.read_icd(os.path.join(d, "icd.json"))
    assert info["library_exists"] and info["kind"] == "intel" and info["arch"] == "64"
    with open(os.path.join(d, "bare.json"), "w") as f:
        f.write('{"ICD": {"library_path": "libvulkan_intel.so"}}')
    info = driver.read_icd(os.path.join(d, "bare.json"), lib_dirs=(os.path.join(d, "none"), os.path.join(d, "lib")))
    assert info["library"] == os.path.join(d, "lib", "libvulkan_intel.so")
    with open(os.path.join(d, "broken.json"), "w") as f:
        f.write("{not json")
    assert driver.read_icd(os.path.join(d, "broken.json"))["kind"] == "unknown"


def test_mesa_version_across_chunks(tmp_path):
    p = tmp_path / "big.so"
    size = 4 << 20
    s = b"Mesa 26.3.2"
    data = bytearray(size * 2)
    data[size - 5:size - 5 + len(s)] = s          # across the first chunk's end
    data[100:100 + len(b"Mesa 26.1.2")] = b"Mesa 26.1.2"
    data[size + 1000:size + 1000 + len(s)] = s
    p.write_bytes(bytes(data))
    driver._cache.clear()
    assert driver.mesa_version(str(p))["version"] == "26.3.2"   # two of 26.3.2 against one of 26.1.2


def test_gpu_sysfs(tree):
    drm = tree.sysfs("0xb082")
    assert gpu.intel_gpu(drm) == {"card": "card1", "vendor": 0x8086, "device": 0xB082}
    other = os.path.join(tree.root, "amd")
    d = os.path.join(other, "card0", "device")
    os.makedirs(d)
    (open(os.path.join(d, "vendor"), "w")).write("0x1002\n")
    (open(os.path.join(d, "device"), "w")).write("0x1681\n")
    assert gpu.intel_gpu(other) is None
    assert gpu.gpus(os.path.join(tree.root, "none")) == []


def test_gpu_ids_and_package_state(tree):
    pkg = tree.package(tree.home)
    ids = package.read_gpu_ids(os.path.join(pkg, "layer", "gpu-ids.txt"))
    assert ids == {0xB082: "xe3", 0x64A0: "xe2"}
    st = package.state(pkg)
    assert st["ready"] and st["version"] == "20261219" and st["xess_sdk"] == "v3.0.2" and st["missing"] == []
    os.unlink(os.path.join(pkg, "layer", "libVkLayer_xess_xmx.so"))
    st = package.state(pkg)
    assert not st["ready"] and st["missing"] == ["layer/libVkLayer_xess_xmx.so"]
    assert package.state(None)["present"] is False
    assert package.find_packages(tree.home) == [pkg]
    nocc = tree.package(os.path.join(tree.root, "other"), compiler=False)
    assert package.state(nocc)["compiler"] is False


def test_mesa_version_of_a_distribution_build(tmp_path):
    p = tmp_path / "libvulkan_intel.so"
    p.write_bytes(b"\0Mesa 26.I\0%s 26.3.2 build\0" + b'{"type":"rpm","name":"mesa","version":"26.3.2-1.fc45",'
                  b'"architecture":"x86_64"}\0libvulkan_intel.so-26.3.2-1.fc45.x86_64.debug\0')
    driver._cache.clear()
    assert driver.mesa_version(str(p)) == {"version": "26.3.2", "series": "26.3", "devel": False, "git": None}
