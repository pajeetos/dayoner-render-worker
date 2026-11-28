"""RunPod Serverless handler: Imba's CPU worker for video edits and funnel crawls.

The image carries the tools (Node with the worker's packages, headless Chrome, ffmpeg, the matte venv). The worker's
own code comes with every job, so this public image holds no product code and a new worker version needs no new image.

Job input:
  kind      "drain" (default), "probe" (checks the tools, calls nobody) or "replay" (below)
  scripts   {"index.mjs": "...", "crawl.mjs": "...", ...}: the worker's files, written next to its packages
  package   the worker's package.json; when its packages differ from the image's, the job installs them first
  deadline  seconds after which the worker takes no new task (default 2400); a task it already has runs to its end

A drain job runs the worker once: it asks Imba for tasks until none is left, does each one and reports it, then
stops. Imba's address and the worker's secret come from the endpoint's environment (DAYONER_URL, WORKER_SECRET);
a job never carries them.

kind "run": one of the job's scripts run once, its last printed JSON line returned (checks of the image).

kind "replay": a past render task ({"task": {"kind": "render", "input": {...}}}, plus scripts) rendered here and
reported to nobody, to try a new image on a real edit. Output: the render's numbers and "sheet", a JPEG contact sheet of
six frames (base64), so the result can be looked at.

Output: {"tasks": [{"id", "kind", "ok", "sec"}], "exit", "totalSec"}, the probe's findings, or {"error": "..."}.
"""
import base64
import json
import os
import re
import subprocess
import time

import runpod

APP = "/app"
NAME = re.compile(r"^[a-z][a-z0-9_-]*\.(mjs|py)$")
MAX_SCRIPT = 2 * 1024 * 1024
SUMMARY = "/tmp/drain-summary.json"


def quiet(cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (p.stdout or p.stderr).strip()
    except Exception as err:  # noqa: BLE001 - a probe reports, it does not fail
        return f"error: {err}"


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def probe(_job):
    chrome = quiet(["node", "-e", "import('puppeteer').then(async (p) => console.log(await p.default.executablePath()))"], 120)
    return {
        "node": quiet(["node", "-v"]),
        "ffmpeg": quiet(["ffmpeg", "-hide_banner", "-version"]).splitlines()[0:1],
        "chrome": chrome,
        "chromeExists": os.path.exists(chrome),
        "matte": quiet(["/opt/dayoner-matte/bin/python", "-c", "import ai_edge_litert, numpy; print('ok')"], 120),
        "producer": quiet(["node", "-e", "import('@hyperframes/producer').then(() => console.log('ok'))"], 120),
        "cpus": os.cpu_count(),
        "affinity": len(os.sched_getaffinity(0)),
        "cpuMax": read("/sys/fs/cgroup/cpu.max"),
        "memoryMax": read("/sys/fs/cgroup/memory.max"),
        "env": sorted(k for k in ("DAYONER_URL", "WORKER_SECRET", "ALSO_HOSTS", "PRODUCER_MAX_WORKERS") if os.environ.get(k)),
    }


def deps(text):
    pkg = json.loads(text)
    return {**(pkg.get("dependencies") or {}), **(pkg.get("optionalDependencies") or {})}


def write_scripts(scripts):
    if not isinstance(scripts, dict) or "index.mjs" not in scripts:
        raise ValueError("scripts must hold index.mjs")
    for name, text in scripts.items():
        if not NAME.match(name) or not isinstance(text, str) or len(text) > MAX_SCRIPT:
            raise ValueError(f"bad script: {str(name)[:40]}")
    for name, text in scripts.items():
        with open(os.path.join(APP, name), "w") as f:
            f.write(text)


def ensure_packages(pkg):
    """A worker that needs other packages than the image has gets them installed (slow, but it works)."""
    if not isinstance(pkg, str) or not pkg:
        return False
    with open(os.path.join(APP, "package.json")) as f:
        if deps(f.read()) == deps(pkg):
            return False
    with open(os.path.join(APP, "package.json"), "w") as f:
        f.write(pkg)
    subprocess.run(["npm", "install", "--omit=dev", "--no-audit", "--no-fund"], cwd=APP, check=True, timeout=900)
    return True


def drain(job):
    inp = job.get("input") or {}
    t0 = time.time()
    if not os.environ.get("DAYONER_URL") or len(os.environ.get("WORKER_SECRET", "")) < 32:
        return {"error": "the endpoint has no DAYONER_URL or WORKER_SECRET"}
    try:
        write_scripts(inp.get("scripts"))
        installed = ensure_packages(inp.get("package"))
    except (ValueError, OSError, subprocess.SubprocessError) as err:
        return {"error": str(err)[:300]}
    deadline = int(inp.get("deadline") or 2400)
    deadline = max(60, min(deadline, 3 * 3600))
    if os.path.exists(SUMMARY):
        os.remove(SUMMARY)
    env = {**os.environ, "WORKER_ONCE": "1", "WORKER_DEADLINE_SEC": str(deadline), "WORKER_SUMMARY": SUMMARY}
    # HyperFrames sizes its Chrome pool by the host's cores, not this container's share of them.
    env.setdefault("PRODUCER_MAX_WORKERS", "3")
    p = subprocess.Popen(["node", "index.mjs"], cwd=APP, env=env)
    try:
        code = p.wait(timeout=deadline + 3600)
    except subprocess.TimeoutExpired:
        p.kill()
        code = -9
    tasks = []
    try:
        with open(SUMMARY) as f:
            tasks = json.load(f).get("tasks", [])
    except (OSError, ValueError):
        pass
    return {"tasks": tasks, "exit": code, "installed": installed, "totalSec": round(time.time() - t0, 1)}


def replay(job):
    inp = job.get("input") or {}
    t0 = time.time()
    task = inp.get("task")
    if not isinstance(task, dict) or task.get("kind") != "render":
        return {"error": "replay takes one render task"}
    try:
        write_scripts(inp.get("scripts"))
        ensure_packages(inp.get("package"))
    except (ValueError, OSError, subprocess.SubprocessError) as err:
        return {"error": str(err)[:300]}
    with open("/tmp/replay-task.json", "w") as f:
        json.dump(task, f)
    for path in (SUMMARY, "/tmp/replay.mp4", "/tmp/replay-sheet.jpg"):
        if os.path.exists(path):
            os.remove(path)
    env = {**os.environ, "WORKER_REPLAY": "/tmp/replay-task.json", "WORKER_REPLAY_OUT": "/tmp/replay.mp4", "WORKER_SUMMARY": SUMMARY}
    env.setdefault("PRODUCER_MAX_WORKERS", "3")
    p = subprocess.run(["node", "index.mjs"], cwd=APP, env=env, capture_output=True, text=True, timeout=3600)
    out = {}
    try:
        with open(SUMMARY) as f:
            out = json.load(f).get("replay", {})
    except (OSError, ValueError):
        pass
    sheet = None
    if os.path.exists("/tmp/replay.mp4"):
        dur = out.get("durationSec") or 6
        quiet(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/replay.mp4", "-vf", f"fps=6/{max(1, float(dur)):.2f},scale=180:-2,tile=6x1", "-frames:v", "1", "/tmp/replay-sheet.jpg"], 120)
        if os.path.exists("/tmp/replay-sheet.jpg"):
            with open("/tmp/replay-sheet.jpg", "rb") as f:
                sheet = base64.b64encode(f.read()).decode()
    return {**out, "exit": p.returncode, "log": (p.stdout + p.stderr)[-3000:], "sheet": sheet, "totalSec": round(time.time() - t0, 1)}


def run_script(job):
    """kind "run": one of the job's own scripts, run once (a check of the image, e.g. a world3d render with a test
    plan); it prints one JSON line last, which is the output. Reports to nobody."""
    inp = job.get("input") or {}
    t0 = time.time()
    entry = inp.get("entry")
    try:
        write_scripts(inp.get("scripts"))
        ensure_packages(inp.get("package"))
        if not isinstance(entry, str) or entry not in inp.get("scripts", {}):
            raise ValueError("entry must be one of the scripts")
    except (ValueError, OSError, subprocess.SubprocessError) as err:
        return {"error": str(err)[:300]}
    # the arguments go in a file: an environment variable has a size limit (E2BIG)
    with open("/tmp/run-input.json", "w") as f:
        json.dump(inp.get("args") or {}, f)
    env = {**os.environ, "RUN_INPUT_FILE": "/tmp/run-input.json"}
    p = subprocess.run(["node", entry], cwd=APP, env=env, capture_output=True, text=True, timeout=3000)
    out = {}
    for line in reversed((p.stdout or "").strip().splitlines()):
        try:
            out = json.loads(line)
            break
        except ValueError:
            continue
    return {"result": out, "exit": p.returncode, "log": (p.stdout + p.stderr)[-3000:], "totalSec": round(time.time() - t0, 1)}


def handler(job):
    kind = (job.get("input") or {}).get("kind", "drain")
    if kind == "probe":
        return probe(job)
    if kind == "drain":
        return drain(job)
    if kind == "replay":
        return replay(job)
    if kind == "run":
        return run_script(job)
    return {"error": f"unknown kind: {str(kind)[:40]}"}


runpod.serverless.start({"handler": handler})
