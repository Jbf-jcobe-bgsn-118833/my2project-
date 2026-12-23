#!/usr/bin/env bash
# 搏击复盘两级抽帧模板。
# 用法:
#   概览扫描(一级): ./extract_frames.sh <video.mp4> <out_dir> [crop_w:crop_h:x:y]
#   精读单帧(二级): ./extract_frames.sh <video.mp4> --frame <秒> [out.jpg]
#   换帧密帧(二级): ./extract_frames.sh <video.mp4> --dense <中心秒> [±秒=3] [out_dir]
# 示例:
#   ./extract_frames.sh fight.mp4 frames "440:320:140:450"
#   ./extract_frames.sh fight.mp4 --frame 44 detail/d_44s.jpg
#   ./extract_frames.sh fight.mp4 --dense 44 3 dense/
#
# 一级 概览扫描: 按视频时长分级限速抽帧, 裁人物区缩小后按 3×3 网格拼版浏览, 记录可疑时间码。
#   时长 <=30s   : 2fps (每 0.5s 一帧)
#   30s–3min     : 1fps (每 1s 一帧)
#   >3min        : 0.5fps (每 2s 一帧)
#   概览帧只用于定位, 不在概览帧上下结论。
# 二级 精读核实: --frame 取全分辨率单帧放大核对; 结论只在精读帧上下。
#   --dense 在中心秒前后区间按 2fps 抽密帧, 仅用于换帧比选, 不作为结论依据。
#   裁剪框以双方完整入镜为准, 不切护腿或出拳手臂; 人物占比可略小。

set -euo pipefail

VIDEO="${1:?缺少视频路径}"
shift || true

get_duration() {
  # 一级优先 ffprobe；缺失/读取失败回退解析 `ffmpeg -i` stderr 的 Duration（口径同后端 probe_duration）
  if command -v ffprobe >/dev/null 2>&1; then
    local probe
    probe="$(ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$VIDEO" 2>/dev/null || true)"
    if [ -n "$probe" ]; then printf '%s' "$probe"; return 0; fi
  fi
  local meta dur
  meta="$(ffmpeg -i "$VIDEO" 2>&1 || true)"
  dur="$(printf '%s' "$meta" | sed -nE 's/.*Duration: *([0-9]+):([0-9]+):([0-9]+(\.[0-9]+)?).*/\1 \2 \3/p' | head -1)"
  if [ -n "$dur" ]; then
    set -- $dur
    awk -v h="$1" -v m="$2" -v s="$3" 'BEGIN{print h*3600+m*60+s}'
  fi
}

MODE="${1:-overview}"

# ===== 二级: 精读单帧 =====
if [ "$MODE" = "--frame" ]; then
  SEC="${2:?--frame 需指定秒数}"
  OUT="${3:-frame.jpg}"
  DUR="$(get_duration)"
  if [ -n "$DUR" ] && ! awk -v s="$SEC" -v d="$DUR" 'BEGIN{exit !(s>=0 && s<=d)}'; then
    echo "提示: 秒数 $SEC 超出视频时长 ${DUR}s, 仍尝试抽取。"
  fi
  mkdir -p "$(dirname "$OUT")"
  ffmpeg -v error -ss "$SEC" -i "$VIDEO" -frames:v 1 -q:v 2 "$OUT"
  echo "精读帧: $OUT"
  exit 0
fi

# ===== 二级: 换帧密帧 =====
if [ "$MODE" = "--dense" ]; then
  CENTER="${2:?--dense 需指定中心秒}"
  SPAN="${3:-3}"
  OUTDIR="${4:-dense}"
  DUR="$(get_duration)"
  START="$(awk -v c="$CENTER" -v s="$SPAN" 'BEGIN{print (c-s<0?0:c-s)}')"
  END="$CENTER"
  if [ -n "$DUR" ]; then
    END="$(awk -v c="$CENTER" -v s="$SPAN" -v d="$DUR" 'BEGIN{e=c+s; print (e>d?d:e)}')"
  fi
  LEN="$(awk -v a="$START" -v b="$END" 'BEGIN{print (b-a<0?0:b-a)}')"
  mkdir -p "$OUTDIR"
  if [ "$LEN" = "0" ]; then
    echo "提示: 区间长度为 0, 请检查中心秒与时长。"
    exit 0
  fi
  ffmpeg -v error -ss "$START" -i "$VIDEO" -t "$LEN" -vf "fps=2,scale=880:-1" -q:v 2 "$OUTDIR/f_%03d.jpg"
  echo "密帧: $OUTDIR (${START}–${END} 秒, 2fps), 仅用于换帧比选, 不作为结论依据。"
  exit 0
fi

# ===== 一级: 概览扫描 =====
OUT="${1:?缺少输出目录}"
CROP="${2:-}"

mkdir -p "$OUT"

# 按时长分级选概览帧率; ffprobe 缺失或读取失败时回落默认 1fps, 不中断脚本
DUR="$(get_duration)"
if [ -n "$DUR" ]; then
  FPS="$(awk -v d="$DUR" 'BEGIN { if (d <= 30) print 2; else if (d <= 180) print 1; else print 0.5 }')"
else
  FPS=1
  echo "提示: 未检测到 ffprobe 或读取时长失败, 按默认 1fps 概览抽帧。"
fi

if [ -n "$CROP" ]; then
  FILTER="fps=$FPS,crop=$CROP,scale=880:-1"
else
  FILTER="fps=$FPS,scale=880:-1"
fi

# 概览帧: f_001 对应第 0 秒, 帧号 n 对应时间 (n-1)/FPS 秒
ffmpeg -v error -i "$VIDEO" -vf "$FILTER" -q:v 2 "$OUT/f_%03d.jpg"

echo "概览帧率: ${FPS} fps, 已输出到: $OUT"
echo "二级精读命令: $0 \"$VIDEO\" --frame <秒> [out.jpg]"
echo "说明: 快速细节处可用 --dense 补密帧; 精读帧确认前不写成结论。"
