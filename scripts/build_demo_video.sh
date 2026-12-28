#!/usr/bin/env bash
# Build the Mizan demo video from screenshots plus one caption per slide.
# Usage: ./build.sh <manifest> <output.mp4>
# Manifest: one line per slide: <png path><TAB><caption>
set -euo pipefail
MANIFEST="${1:?manifest}"
OUT="${2:?output}"
FONT=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
SECS=${SECONDS_PER_SLIDE:-4}
rm -rf slides; mkdir -p slides
n=0
while IFS=$'\t' read -r img cap; do
  [ -z "$img" ] && continue
  n=$((n+1))
  printf '%s' "$cap" > "slides/cap$n.txt"
  ffmpeg -nostdin -hide_banner -loglevel error -y -loop 1 -t "$SECS" -i "$img" \
    -vf "pad=iw:ih+76:0:0:0x0f2b2a,drawtext=fontfile=$FONT:textfile=slides/cap$n.txt:fontcolor=white:fontsize=30:x=(w-text_w)/2:y=h-50,format=yuv420p" \
    -c:v libx264 -preset medium -crf 24 -r 25 "slides/s$(printf '%03d' "$n").mp4"
done < "$MANIFEST"
: > slides/list.txt
for f in slides/s*.mp4; do printf "file '%s'\n" "$(basename "$f")" >> slides/list.txt; done
ffmpeg -nostdin -hide_banner -loglevel error -y -f concat -safe 0 -i slides/list.txt -c copy -movflags +faststart "$OUT"
ffprobe -v error -show_entries format=duration,size -of default=nw=1 "$OUT"
