#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
srt_to_ass.py —— SRT 字幕转 9:16 竖屏高对比度 ASS 字幕工具（纯 Python 标准库，零依赖）

作用：
  将普通 SRT 字幕批量转换为适配抖音/B站/小红书等竖屏短剧的精美 ASS 字幕，
  支持片头金色标题淡入淡出、重点关键词高亮（暖金 / 朱砂红放大）、中文长句智能换行
  （避免拆分双破折号「——」），方便直接用 FFmpeg 烧录成片或二次精修。

用法示例：
  python srt_to_ass.py --srt ep01.srt --ass ep01.ass --title "剧名 · 第1集" --gold "关键词" --red "钩子词"
"""

import argparse
import re
import sys


DEFAULT_STYLE = (
    "Style: Default,Microsoft YaHei,54,&H00E8F1F8,&H00E8F1F8,&H000B0B0D,&H88000000,"
    "-1,0,0,0,100,100,2,0,1,4,2,2,70,70,210,1"
)

TITLE_STYLE = (
    "Style: Title,Microsoft YaHei,68,&H00D8B46C,&H00D8B46C,&H0009090B,&H99000000,"
    "-1,0,0,0,100,100,8,0,1,5,3,8,60,60,150,1"
)

GOLD_COLOR = "&H0058B8F0&"
RED_COLOR = "&H003838E8&"


def parse_args():
    p = argparse.ArgumentParser(description="Convert SRT to ASS for 9:16 vertical drama.")
    p.add_argument("--srt", required=True, help="Input SRT file path")
    p.add_argument("--ass", required=True, help="Output ASS file path")
    p.add_argument("--title", default=None, help="Title text shown 0~3.2s")
    p.add_argument("--gold", default="", help="Comma-separated gold highlight words")
    p.add_argument("--red", default="", help="Comma-separated red highlight words (enlarged to 64)")
    p.add_argument("--width", type=int, default=1080, help="Video width (default 1080)")
    p.add_argument("--height", type=int, default=1920, help="Video height (default 1920)")
    return p.parse_args()


def parse_srt_time(ts):
    """Parse HH:MM:SS,mmm -> milliseconds."""
    m = re.match(r"^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*$", ts)
    if not m:
        raise ValueError("Invalid SRT timestamp: %r" % ts)
    h, mi, s, ms = m.groups()
    ms = ms.ljust(3, "0")
    return int(h) * 3600000 + int(mi) * 60000 + int(s) * 1000 + int(ms)


def format_ass_time(ms):
    """Milliseconds -> H:MM:SS.cc"""
    if ms < 0:
        ms = 0
    cs = int(round(ms / 10.0))
    h = cs // 360000
    cs %= 360000
    m = cs // 6000
    cs %= 6000
    s = cs // 100
    c = cs % 100
    return "%d:%02d:%02d.%02d" % (h, m, s, c)


def parse_srt(path):
    """Parse SRT file into list of (start_ms, end_ms, text)."""
    with open(path, "r", encoding="utf-8-sig") as f:
        content = f.read()
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", content.strip())
    entries = []
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        idx = 0
        if re.match(r"^\d+$", lines[0].strip()):
            idx = 1
        if idx >= len(lines):
            continue
        time_line = lines[idx]
        m = re.match(r"^\s*(.+?)\s*-->\s*(.+?)\s*$", time_line)
        if not m:
            continue
        try:
            start = parse_srt_time(m.group(1))
            end = parse_srt_time(m.group(2))
        except ValueError:
            continue
        text_lines = lines[idx + 1:]
        text = " ".join(ln.strip() for ln in text_lines)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            entries.append((start, end, text))
    return entries


def split_words(s):
    if not s:
        return []
    return [w.strip() for w in s.split(",") if w.strip()]


def escape_ass_text(s):
    """Escape ASS special characters in plain text."""
    s = s.replace("\\", "\\\\")
    s = s.replace("{", "\\{")
    s = s.replace("}", "\\}")
    return s


def build_highlight_pattern(gold_words, red_words):
    """Build regex matching any highlight word, longest first."""
    items = []
    for w in gold_words:
        items.append((w, "gold"))
    for w in red_words:
        items.append((w, "red"))
    items.sort(key=lambda x: len(x[0]), reverse=True)
    if not items:
        return None, {}
    mapping = {}
    for w, kind in items:
        mapping[w] = kind
    pattern = "|".join(re.escape(w) for w, _ in items)
    return re.compile(pattern), mapping


def apply_highlights(text, pattern, mapping):
    """Return ASS text with highlight tags. Also return plain text (without tags)."""
    if pattern is None:
        return escape_ass_text(text), text
    out = []
    plain = []
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            seg = text[pos:m.start()]
            out.append(escape_ass_text(seg))
            plain.append(seg)
        word = m.group(0)
        kind = mapping.get(word)
        if kind == "gold":
            out.append("{\\c%s}%s{\\r}" % (GOLD_COLOR, escape_ass_text(word)))
        elif kind == "red":
            out.append("{\\c%s\\fs64}%s{\\r}" % (RED_COLOR, escape_ass_text(word)))
        else:
            out.append(escape_ass_text(word))
        plain.append(word)
        pos = m.end()
    if pos < len(text):
        seg = text[pos:]
        out.append(escape_ass_text(seg))
        plain.append(seg)
    return "".join(out), "".join(plain)


def find_break_index(plain):
    """Find a suitable break index in plain text for long lines."""
    n = len(plain)
    if n <= 18:
        return -1
    mid = n / 2.0
    # Priority 1: semicolon or dash (never split double em-dash "——")
    candidates = []
    i = 0
    while i < n:
        ch = plain[i]
        if ch in "；;—–-":
            end_i = i + 1
            while end_i < n and plain[end_i] in "—–-":
                end_i += 1
            candidates.append(end_i)
            i = end_i
            continue
        i += 1
    if candidates:
        return min(candidates, key=lambda pos: abs(pos - mid))
    # Priority 2: comma
    commas = [i for i, ch in enumerate(plain) if ch in "，,"]
    if commas:
        best = min(commas, key=lambda i: abs((i + 1) - mid))
        return best + 1
    # Priority 3: space
    spaces = [i for i, ch in enumerate(plain) if ch == " "]
    if spaces:
        best = min(spaces, key=lambda i: abs(i - mid))
        return best + 1
    # Fallback: middle
    return int(mid)


def insert_line_break(ass_text, plain):
    """Insert \\N into ass_text at a suitable position based on plain text."""
    idx = find_break_index(plain)
    if idx <= 0 or idx >= len(plain):
        return ass_text
    # We need to map plain index to ass_text index, skipping ASS tags.
    # Walk ass_text, counting visible characters.
    visible = 0
    i = 0
    L = len(ass_text)
    while i < L:
        if ass_text[i] == "{":
            j = ass_text.find("}", i)
            if j == -1:
                break
            i = j + 1
            continue
        if ass_text[i] == "\\" and i + 1 < L and ass_text[i + 1] in "{}":
            # escaped char
            if visible == idx:
                return ass_text[:i] + "\\N" + ass_text[i:]
            visible += 1
            i += 2
            continue
        if visible == idx:
            return ass_text[:i] + "\\N" + ass_text[i:]
        visible += 1
        i += 1
    return ass_text


def build_ass(entries, args):
    gold_words = split_words(args.gold)
    red_words = split_words(args.red)
    pattern, mapping = build_highlight_pattern(gold_words, red_words)

    lines = []
    lines.append("[Script Info]")
    lines.append("ScriptType: v4.00+")
    lines.append("PlayResX: %d" % args.width)
    lines.append("PlayResY: %d" % args.height)
    lines.append("WrapStyle: 2")
    lines.append("ScaledBorderAndShadow: yes")
    lines.append("YCbCr Matrix: TV.709")
    lines.append("")
    lines.append("[V4+ Styles]")
    lines.append("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
    lines.append(DEFAULT_STYLE)
    lines.append(TITLE_STYLE)
    lines.append("")
    lines.append("[Events]")
    lines.append("Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text")

    if args.title:
        title_text = escape_ass_text(args.title.strip())
        lines.append(
            "Dialogue: 0,0:00:00.00,0:00:03.20,Title,,0,0,0,,{\\fad(180,500)}%s" % title_text
        )

    for start, end, text in entries:
        ass_text, plain = apply_highlights(text, pattern, mapping)
        if len(plain) > 18:
            ass_text = insert_line_break(ass_text, plain)
        lines.append(
            "Dialogue: 0,%s,%s,Default,,0,0,0,,%s"
            % (format_ass_time(start), format_ass_time(end), ass_text)
        )

    return "\n".join(lines) + "\n"


def main():
    args = parse_args()
    try:
        entries = parse_srt(args.srt)
    except Exception as e:
        sys.stderr.write("Error reading SRT: %s\n" % e)
        sys.exit(1)
    ass_content = build_ass(entries, args)
    try:
        with open(args.ass, "w", encoding="utf-8") as f:
            f.write(ass_content)
    except Exception as e:
        sys.stderr.write("Error writing ASS: %s\n" % e)
        sys.exit(1)


if __name__ == "__main__":
    main()