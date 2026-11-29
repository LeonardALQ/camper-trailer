#!/bin/sh
# `make video`: render the walkthrough from the build's glb, encode it and write site/public/video/. Runs in the
# render image (docker/render). A stopped render resumes: frames already in $FRAMES are kept and skipped.
#   GLB      the model: build/trailer/trailer-camp.glb (steps out, doors open) when the build wrote it, else
#            build/trailer/trailer.glb
#   FRAMES   where the frames go, build/render/frames (deleted once the video is encoded). Empty it when the glb
#            changed since its frames were made
#   SAMPLES  Cycles' most samples a pixel, with adaptive sampling and the denoiser
#   SAMPLES_WET  the same for the frames that look into the wet room
#   THREADS  CPU threads for Cycles, at most 64 (48 while another build shares the host)
set -eu
if [ -z "${GLB:-}" ]; then
  GLB=build/trailer/trailer.glb
  [ -f build/trailer/trailer-camp.glb ] && GLB=build/trailer/trailer-camp.glb
fi
FRAMES=${FRAMES:-build/render/frames}
SAMPLES=${SAMPLES:-7}
SAMPLES_WET=${SAMPLES_WET:-10}
THRESHOLD=${THRESHOLD:-0.05}
THREADS=${THREADS:-48}
KBPS=${KBPS:-3400}
OUT=site/public/video
mkdir -p "$FRAMES" "$OUT"
blender -b --factory-startup -P render/walkthrough.py -- --glb "$GLB" --mode video --out "$FRAMES" \
  --samples "$SAMPLES" --samples-wet "$SAMPLES_WET" --threshold "$THRESHOLD" --threads "$THREADS" --guiding 0
# two passes at a fixed bitrate keep the file near 20 MB or under
cd "$FRAMES"
ffmpeg -hide_banner -loglevel error -y -framerate 30 -i f%04d.jpg -c:v libx264 -preset slow -b:v "${KBPS}k" \
  -pass 1 -passlogfile x264 -pix_fmt yuv420p -an -f mp4 /dev/null
ffmpeg -hide_banner -loglevel error -y -framerate 30 -i f%04d.jpg -c:v libx264 -preset slow -b:v "${KBPS}k" \
  -pass 2 -passlogfile x264 -pix_fmt yuv420p -movflags +faststart -an walkthrough.mp4
cd - >/dev/null
mv "$FRAMES/walkthrough.mp4" "$OUT/walkthrough.mp4"
/opt/blender/4.5/python/bin/python3.11 render/meta.py "$GLB" "$FRAMES" "$OUT"
rm -f "$FRAMES"/f*.jpg "$FRAMES"/x264* "$FRAMES"/frames.log "$FRAMES"/render.json "$FRAMES"/clearance.json
echo "video: $(ls -l "$OUT/walkthrough.mp4" | awk '{print $5}') bytes, frames deleted"
