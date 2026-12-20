#!/usr/bin/env python3
"""Development helper (not part of the plugin), for device tests over SSH: runs the panel's switch flows through
Decky's own connection to the plugin and Steam's API, as the frontend does (read launch options, backend call,
SetAppLaunchOptions, read back, confirm). Needs steam-js.py next to it.
  flow.py call METHOD [JSON ARGS...]
  flow.py inject APPID [on|off] [JSON OPTS]
  flow.py options APPID [NEW]"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
spec = importlib.util.spec_from_file_location("steamjs", os.path.join(os.path.dirname(os.path.abspath(__file__)), "steam-js.py"))
sj = importlib.util.module_from_spec(spec); spec.loader.exec_module(sj)
os.environ.setdefault("STEAM_JS_TIMEOUT", "1200")
API = "window.__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit.connect(1,'decky-xess')"

def js(expr):
    r = sj.evaluate(expr).get("result", {})
    if "exceptionDetails" in r:
        raise RuntimeError(json.dumps(r["exceptionDetails"])[:500])
    return r.get("result", {}).get("value")

def call(method, *args):
    return js("%s.call(%s)" % (API, ", ".join(json.dumps(a) for a in (method,) + args)))

def read_opts(appid):
    return js("new Promise(res => { let done=false; const r = SteamClient.Apps.RegisterForAppDetails(%d, d => "
              "{ if (!done && d && typeof d.strLaunchOptions === 'string') { done=true; setTimeout(()=>r.unregister(),0); "
              "res(d.strLaunchOptions); } }); setTimeout(()=>{ if(!done){done=true; r.unregister(); res(null);} }, 3000); })" % appid)

def write_opts(appid, s):
    js("SteamClient.Apps.SetAppLaunchOptions(%d, %s)" % (appid, json.dumps(s)))
    time.sleep(0.5)
    return read_opts(appid)

cmd = sys.argv[1]
if cmd == "call":
    print(json.dumps(call(sys.argv[2], *[json.loads(a) for a in sys.argv[3:]]), indent=1))
elif cmd == "options":
    appid = int(sys.argv[2])
    print(json.dumps(write_opts(appid, sys.argv[3]) if len(sys.argv) > 3 else read_opts(appid)))
elif cmd == "inject":
    appid, on = int(sys.argv[2]), sys.argv[3] == "on"
    opts = read_opts(appid)
    print("before:", json.dumps(opts))
    res = call("enable_inject", appid, opts, json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}, False) if on \
        else call("disable_inject", appid, opts, False)
    print("backend:", json.dumps(res)[:800])
    if res.get("error"):
        sys.exit(1)
    if res.get("changed") or not on:
        back = write_opts(appid, res["options"]) if res.get("changed") else opts
        print("read back:", json.dumps(back))
        print("confirm:", json.dumps(call("confirm_options", appid, back or "")))
