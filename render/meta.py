"""Write site/public/video/walkthrough.json and the poster walkthrough.jpg after `make video` encodes the frames.

    python3 render/meta.py GLB FRAMES OUT

The revision is the build's own stamp in build/trailer/trailer.json ("git"), the model the glb came from.
"""
import datetime
import json
import os
import shutil
import sys

glb, frames, out = sys.argv[1:4]
build = json.load(open(os.path.join(os.path.dirname(glb), "trailer.json")))
render = json.load(open(os.path.join(frames, "render.json")))
poster = os.path.join(frames, "f%04d.jpg" % render["poster_frame"])
shutil.copyfile(poster, os.path.join(out, "walkthrough.jpg"))
mp4 = os.path.join(out, "walkthrough.mp4")
meta = {
    "revision": build.get("git", "unknown"),
    "date": datetime.date.today().isoformat(),
    "frames": render["frames"],
    "fps": render["fps"],
    "duration_s": round((render["frames"]) / render["fps"], 2),
    "size_bytes": os.path.getsize(mp4),
    "render": render["settings"],
    "seconds_per_frame": render["seconds_per_frame"],
    "render_minutes": render["render_minutes"],
    "clearance": render["clearance"],
    "model": render.get("model"),
    "encode": {"codec": "H.264 (libx264), two passes", "pix_fmt": "yuv420p", "faststart": True,
               "kbps": int(os.environ.get("KBPS", "3400"))},
}
with open(os.path.join(out, "walkthrough.json"), "w") as f:
    json.dump(meta, f, indent=1)
print(json.dumps(meta))
