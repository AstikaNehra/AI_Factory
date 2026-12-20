import json
import os
import shutil
import subprocess

from .errors import GateNotRun, PolicyDenied


def run_fixed(ctx, name, core_rel, tests_rel):
    """Allowlisted, fixed-argv runner. Callers pass names, never shell strings or raw paths."""
    if name != "js_unit":
        raise PolicyDenied("unknown runner %r (allowlist: js_unit)" % name)
    exe = shutil.which("osascript")
    if exe is None:
        raise GateNotRun("osascript (JavaScriptCore) not available: js_unit NOT_RUN")
    core, tests = ctx.policy.safe_path(core_rel), ctx.policy.safe_path(tests_rel)
    p = subprocess.run([exe, "-l", "JavaScript", tests, core], capture_output=True, text=True, timeout=60,
                       cwd=os.path.dirname(tests), env={"PATH": "/usr/bin:/bin"})
    if p.returncode != 0:
        raise RuntimeError("js_unit runner failed: " + p.stderr[-300:])
    return json.loads(p.stdout)


VIDEO_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "video.swift")


def _video_tool(ctx):
    """Compile the Swift renderer (fixed argv) into the workspace, cached by source hash."""
    import hashlib
    swiftc = shutil.which("swiftc")
    if swiftc is None:
        raise GateNotRun("swiftc not available: video render NOT_RUN")
    src = open(VIDEO_SRC, "rb").read()
    tools = ctx.policy.safe_path("tools")
    os.makedirs(os.path.join(tools, "tmp"), exist_ok=True)
    name = "video-" + hashlib.sha256(src).hexdigest()[:10]
    exe = os.path.join(tools, name)
    cache = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build", name)  # our own build output (project dir), not user data
    if not os.path.exists(exe) and os.path.exists(cache):
        shutil.copy2(cache, exe)
    if not os.path.exists(exe):
        p = subprocess.run([swiftc, "-swift-version", "5", "-O", VIDEO_SRC, "-o", exe], capture_output=True, text=True, timeout=240,
                           env={"PATH": "/usr/bin:/bin", "TMPDIR": os.path.join(tools, "tmp"), "HOME": os.environ.get("HOME", "/")})
        if p.returncode != 0:
            raise RuntimeError("swiftc failed: " + p.stderr[-300:])
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        shutil.copy2(exe, cache)
    return exe, os.path.join(tools, "tmp")


def run_video(ctx, spec, kind="render"):
    """spec: {html, readDir, title, scenes}. html/readDir are workspace-relative. Returns (probe_json, {name: bytes})."""
    ctx.policy.check_write("video render")
    exe, tmp = _video_tool(ctx)
    out_mp4, out_png = os.path.join(tmp, "demo.mp4"), os.path.join(tmp, "thumb.png")
    full = dict(spec, html=ctx.policy.safe_path(spec["html"]), readDir=ctx.policy.safe_path(spec["readDir"]), out=out_mp4, thumb=out_png)
    spec_path = os.path.join(tmp, "spec.json")
    with open(spec_path, "w") as f:
        json.dump(full, f)
    env = {"PATH": "/usr/bin:/bin", "TMPDIR": tmp}
    for p in (out_mp4, out_png):
        if os.path.exists(p):
            os.remove(p)
    r = subprocess.run([exe, "render", spec_path], capture_output=True, text=True, timeout=120, env=env)
    if r.returncode != 0:
        raise GateNotRun("video render failed (NOT_RUN): " + r.stderr[-200:])
    pr = subprocess.run([exe, "probe", out_mp4], capture_output=True, text=True, timeout=60, env=env)
    probe = json.loads(pr.stdout)
    return probe, {"demo.mp4": open(out_mp4, "rb").read(), "thumbnail.png": open(out_png, "rb").read()}
