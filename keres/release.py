import argparse
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import textwrap
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "Kara-Effector-Yuzu-Effects.lua"
BRIDGE = ROOT / "Kara-Effector-Keres.lua"
TARGETS = {
    "linux-x64": ("x86_64-unknown-linux-musl", "x86_64-linux-musl"),
    "linux-arm64": ("aarch64-unknown-linux-musl", "aarch64-linux-musl"),
    "windows-x64": ("windows-x64", "x86_64-windows-gnu"),
    "windows-arm64": ("windows-arm64", "aarch64-windows-gnu"),
    "macos-x64": ("macos-x64", "x86_64-macos.14.4"),
    "macos-arm64": ("macos-arm64", "aarch64-macos.14.4"),
}
PACKAGES = ["linux-x64", "linux-arm64", "windows-x64", "windows-arm64", "macos-universal"]
VARIABLE_TOKEN = re.compile(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\[(=*)\[.*?\]\2\])|--[^\n]*""", re.S)
LITERAL = re.compile(r'\s*("(?:\\.|[^"\\])*"|true|false)\s*([,)])')
ESCAPES = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', '\\': '\\'}


def unquote(token):
    if token in {"true", "false"}:
        return "1" if token == "true" else "0"

    def replace(match):
        code = match[1]
        return chr(int(code)) if code.isdigit() else ESCAPES[code]

    return re.sub(r"\\([0-9]{1,3}|.)", replace, token[1:-1])


def records():
    for number, line in enumerate(SOURCE.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("--"):
            continue
        match = re.match(r"\s*(?:\w+\s*=\s*)?effector\.create_fx\(", line)
        if not match:
            raise ValueError(f"{SOURCE}:{number} declaración desconocida")
        fields = []
        cursor = match.end()
        while part := LITERAL.match(line, cursor):
            fields.append(unquote(part[1]))
            cursor = part.end()
            if part[2] == ")":
                break
        if not part or line[cursor:].strip() or not 31 <= len(fields) <= 35:
            raise ValueError(f"{SOURCE}:{number} declaración inválida")
        fields[1] = fields[1].replace("_", " ")
        fields.extend(["Lua", "0", "0", ""][len(fields) - 31:])
        yield fields


def encode(fields):
    return "\t".join(s.replace("%", "%25").replace("\t", "%09")
                     .replace("\n", "%0A").replace("\r", "%0D") for s in fields).encode()


def distill_curve(fields):
    name, source = fields[1], fields[30]
    if name.startswith("Bezier Heart "):
        fields[30] = (
            source.split("heart =", 1)[0] +
            "radius = 3.4;\nside = (-1)^J * radius;\n"
            "points = {0, -5*radius, 12*side, -19*radius, 22*side, 2*radius, 0, 10*radius};\n" +
            source.split("end;\n", 1)[1]
        )
    elif source.startswith(("pnt = function", "pnt2 = function")) and "math.bezier" in fields[13]:
        item = "syl" if fields[2] == "Syl" else "word"
        replay = " + J" if source.startswith("pnt2") else ""
        fields[26] = fields[26].replace("pnt( )", "points").replace("pnt2( )", "points")
        fields[30] = (
            "amplitude = 0.5;\n"
            f"w = {item}.i == {item}.n and 1.25 * {item}.height or line.{item}[{item}.i + 1].center - {item}.center;\n"
            f"h = amplitude * {item}.height * (-1)^({item}.i{replay});\n"
            "points = {0, h, w/2, h, w/2, -h, w, -h}"
        )
    elif name.startswith("Jason Bourne "):
        count, height = ("ceil(syl.dur / 150)", "0.75") if name.endswith("HL") else ("R(2, 3)", "0.65")
        fields[30] = (
            f"steps = {count};\nDx = syl.height;\nDy = {height} * syl.height;\n"
            "end_x = syl.i == syl.n and syl.height or line.syl[syl.i + 1].center - syl.center;\n"
            "points = shape.stairs(steps, Dx, Dy, end_x)"
        )
    else:
        return
    fields[13], fields[14] = 'math.bezier("x", points)', 'math.bezier("y", points)'


def typed_list(match):
    key, values = match.groups()
    if key in {"c1", "c3"}:
        return key + " = color.palette" + values
    if key in {"a1", "ranges"}:
        return key + " = table.strings" + values
    if key == "bord":
        return key + " = table.numbers" + values
    fixed = {"sign_x", "sign_y", "Signx", "Signy", "distance", "Offx", "angle", "spin",
             "tilt", "finish", "Size_x", "Size_y", "posx"}
    if key in fixed or key == "times" and '"' not in values:
        return f"{key} = table.numbers({values}, {values.count(',') + 1})"
    return match[0]


def distill_lists(fields):
    fields[30] = re.sub(r"^(\w+)\s*=\s*(\{[^{}\n]+\})", typed_list, fields[30], flags=re.M)
    if "Dx = {" in fields[30] and "Dy = {" in fields[30]:
        fields[30] = fields[30].replace("Dt = R( 4 )", "Dt = table.random_index(Dx, Dy)")
    if fields[1] == "Speckled Karaoke":
        fields[30] = fields[30].replace("pal={", "pal=color.palette{").replace(
            r'format("\\1c&H%s&",pal[R(1,#pal)])', r'"\\1c"..color.pick(pal)')
    choices = re.fullmatch(r"(Shape|shapes|my_shape)\[ (R\( (?:#Shape|2) \)|j) \]", fields[28])
    if choices:
        index = ", j" if choices[2] == "j" else ""
        fields[28] = f"shape.pick({choices[1]}{index})"
    if re.search(r"^(?:[cC]olors|Color)\s*=\s*\{", fields[30], re.M):
        fields[30] = re.sub(r"^([cC]olors|Color)\s*=\s*\{", r"\1 = color.palette{", fields[30], flags=re.M)
        for i in (29, 30):
            fields[i] = re.sub(r"colors\[ R\( [23] \) \]", "color.pick(colors)", fields[i])
            fields[i] = fields[i].replace("colors[ (j + char.i - 2) % 4 + 1 ]", "color.pick(colors, j + char.i - 1)")
            fields[i] = re.sub(r"([cC]olors)\[ (j - 1|j|J) \]", r"color.pick(\1, \2)", fields[i])


def choose(index, values):
    return "".join(f"{index} == {i} and {value} or\n" for i, value in enumerate(values[:-1], 1)) + values[-1]


def distill_shapes(fields):
    name, source = fields[1], fields[30]
    if name in {"Blue Fire Animated I HL", "Blue Fire Animated II HL"}:
        axis = "y" if name.endswith("II HL") else "x"
        normalize = ", origin=true" if axis == "y" else ""
        fields[30] = (source.split("shpfx =", 1)[0] +
                      "amplitude = 6;\nfrequency = 4;\n"
                      f"frames = shape.wave(shp, 1, '{axis}', amplitude, frequency, {{frames=4{normalize}}})")
        fields[28] = "shape.animated(fx.dur, 1.5f, frames)"
    elif name == "Psycho Deformed":
        phase = fields[0]
        unit = "" if phase == "TLfx" else "r"
        shapes = (
            "{\n    shape.wave(path, trim, 'x', Px1, 2, {offset=Px1}),\n"
            "    shape.wave(path, trim, 'x', -Px1, 2, {offset=Px1}),\n"
            "    shape.wave(path, trim, 'x', Px2, 2, {offset=Px2}),\n"
            "    shape.wave(path, trim, 'x', -Px2, 2, {offset=Px2})\n}"
        )
        start, stop, visible = {
            "LIfx": ("l.start_time - span", "l.start_time", "l.start_time + syl.start_time"),
            "LOfx": ("l.start_time + syl.end_time", "l.end_time + tail", "l.end_time + tail + span"),
            "TLfx": ("l.start_time - span", "l.start_time", "l.end_time - span"),
        }[phase]
        times = [start, stop, visible]
        if phase == "TLfx":
            times.append("l.end_time")
        active = "J == 2" if phase == "LOfx" else "J == 1"
        decorated = [f'{s} .. shape.animated(span, step, frames)' for s in re.findall(r'return ("[^"]+") \.\. shape\.animated', source)]
        decorated.insert(0 if phase == "LOfx" else 1, "line.text_stripped" if phase == "TLfx" else "syl.text")
        fields[11], fields[12] = "times[J]", "times[J + 1]"
        fields[28] = choose("J", decorated)
        tail = "tail = 120;\n" if phase == "LOfx" else ""
        fields[30] = (
            f"Px1 = 60{unit};\nPx2 = 200{unit};\ntrim = 4;\nstep = 2f;\n{tail}"
            'assert(step > 0, "La duración de cada cuadro debe ser positiva.");\n'
            "span = 4 * step;\n"
            f"times = {{{', '.join(times)}}};\nreplay(#times - 1);\n"
            f"path = {active} and text.to_shape();\nframes = path and {shapes}"
            + (" or var.rep.frames" if phase == "TLfx" else "")
        )
    elif name == "Amorphous Syl I MultiColor":
        fields[28] = "shape.wave(txt_to_shp, 2, 'y', 4, syl.width / 12 * (-1)^syl.i, {angle=45, center=true})"
        fields[30] = "txt_to_shp = text.to_shape(syl.text)"
    elif name.startswith("Distort Shake ") and "shape.filter" in fields[28]:
        path = "shape.jitter(text.to_shape(), 1, xy, xy, 4)[1]"
        fields[28] = path if name == "Distort Shake I" else f"j == 1 and {path} or syl.text"
    elif name.startswith("Morphism Syl "):
        variant = name.rsplit(" ", 1)[1]
        if variant == "I":
            fields[30] = source.replace("tbl = shape.morphism(", "tbl = table.cyclic(shape.morphism(")
            fields[30] = fields[30].replace(";\ntbl = table.cyclic( tbl )", ")")
        elif variant in ("II", "III", "IV", "V"):
            x = "0" if variant == "V" else "Px"
            y = "0" if variant == "IV" else "Px"
            step = 4 if variant == "V" else 5
            fields[30] = (
                source.split("mi_filter", 1)[0] +
                f"txt1 = shape.filter(text.to_shape(), {step});\n"
                f"txt2 = shape.jitter(txt1, 1, {x}, {y}, 0)[1];\n"
                "tbl = table.cyclic(shape.morphism(syl.dur / 2f, txt1, shape.ratio(txt2, 1.4)))"
            )
        elif variant in ("VII", "VIII", "IX", "X"):
            transform = {
                "VII": "shape.wave(txt1, 0, 'x', (-1)^syl.i * Px, 3)",
                "VIII": "shape.wave(txt1, 0, 'y', (-1)^syl.i * Px, 3 * syl.height / math.max(syl.width, 0.01))",
                "IX": "shape.wave(txt1, 0, 'x', -Px, 2.25, {angle=Ang})",
                "X": "shape.radial(txt1, 0, Px)",
            }[variant]
            head = source[:source.index("mi_filter" if "mi_filter" in source else "txt1 =")]
            tail = source[source.rindex("txt2 ="):].replace("shape.ratio( txt2,", "shape.ratio( deformed,")
            step = 2 if variant == "X" else 3
            fields[30] = head + f"txt1 = shape.filter(text.to_shape(), {step});\ndeformed = {transform};\n" + tail
        elif variant in ("XI", "XII"):
            horizontal = variant == "XI"
            axis = "x" if horizontal else "y"
            amplitude = 6 if horizontal else 8
            frequency = "2.5" if horizontal else "5 * syl.width / math.max(syl.height, 0.01)"
            fields[28] = "shape.animated(syl.dur + 0.33f, 1.5f, waves)"
            fields[30] = (
                f"Px1 = {amplitude}r;\ntrim = 4;\npart = {frequency};\n"
                f"waves = shape.wave(text.to_shape(), trim, '{axis}', Px1, part,\n"
                "    {frames=4, offset=Px1, scale_y=1.25})"
            )
        elif variant == "XIII":
            fields[30] = "Syl = shape.twist(text.to_shape(), 2, 30r)"
        elif variant in ("XIV", "XV", "XVI", "XVII"):
            axis = {"XIV": "xy", "XV": "x", "XVI": "y", "XVII": "xy"}[variant]
            options = "5" if variant == "XIV" else "1, {separate=true}"
            fields[30] = source.split("Syl =", 1)[0] + f"Syl = shape.wave(text.to_shape(), 2, '{axis}', Dxy, {options})"


def distill_quadrants(fields):
    if fields[29] != "clipx(delay)":
        return
    setup, body = fields[30].split("clipx = function", 1)
    start, stop = re.search(r'retime\( "preline", (.+), (.+) \)', body).groups()
    for n, value in enumerate((start, stop), 11):
        sign = "-" if value.startswith("-") else "+"
        fields[n] = f"l.start_time {sign} " + value.lstrip("-").replace("R( delay )", "R(delay)")
    fields[12] = fields[12].replace("l.start_time + l.dur", "l.end_time")
    fields[26] = "4"
    fields[30] = (
        setup + "offset = 4r;\n"
        "rx = (val_width + offset) / 4;\nry = (val_height + offset) / 4;\n"
        "ax = fx.pos_x + (j % 2 == 1 and -rx or rx);\n"
        "ay = fx.pos_y + (j <= 2 and -ry or ry)"
    )
    center = r"\clip(var.loop.ax, var.loop.ay, var.loop.ax, var.loop.ay)"
    area = r"\clip(var.loop.ax - rx, var.loop.ay - ry, var.loop.ax + rx, var.loop.ay + ry)"
    tags = area if fields[0] == "LOfx" else center + rf"\t(0,delay,{area})"
    if fields[0] != "LIfx":
        tags += rf"\te(0,delay,{center})"
    fields[29] = json.dumps(tags)


def distill_aruki(fields):
    if not fields[29].startswith("demox( )"):
        return
    setup, body = fields[30].split("demox = function", 1)
    offset = re.search(r"local delay = (.+)", body)[1]
    setup = setup.replace("1.25 *", "scale *")
    fields[30] = f"scale = 1.25;\nspan = 12f;\noffset = {offset};\n{setup}replay(2)"
    fields[11] = "l.start_time + offset + (J - 1) * l.dur / 2"
    fields[12] = "fx.start_time + l.dur / 2"
    moves = []
    for line, times, fade in zip(re.findall(r"return format\(.+?\S, (fx\.pos_.+) \)", body),
                                 ("0, span", "fx.dur - span, fx.dur"), ("120,0", "0,120")):
        coords = line.replace("tag.only( j == 1, ", "tag.only(j == 1, ").replace(" )", ")")
        moves.append(rf'"\\move({coords}, {times})\\fad({fade})"')
    first, last = moves
    fields[29] = fields[29].replace("demox( )", f"J == 1 and {first} or\n{last}")


def distill_random_text(fields):
    if fields[28] != "char_rand( )":
        return
    source = fields[30]
    glyph = "R(0, 1)" if "R( 0, 1 )" in source else (
        "string.char(R(48, 57))" if "R( 48, 57 )" in source else "string.char(R(97, 122))"
    )
    fields[26] = re.search(r"maxloop\( (\d+) \)", source)[1]
    fields[28] = f"tag.only(J == 1 and j == maxj or J == 2 and j == 1, char.text, {glyph})"
    fields[29] = r'J == 1 and tag.only(j < maxj, "\\alpha200::0") or tag.only(j > 1, "\\alpha20::220")'
    fields[30] = "replay(2);\n"
    if "Dxy" in source:
        distance = re.search(r"local Dxy = (\d+r)", source)[1]
        fields[30] += f"Dxy = {distance};\ndelay = 520;\ninitial = R(-220, 200, 10)"
        axis, sign = re.search(r"fx\.pos_([xy]) ([-+]) Dxy", source).groups()
        opposite = "-" if sign == "+" else "+"
        pos = f"fx.pos_{axis}"
        fields[23 if axis == "x" else 24] = (
            f"J == 1 and {pos} {sign} Dxy * (1 - (j - 1) / maxj) or {pos} {opposite} Dxy * (j - 1) / maxj,\n"
            f"J == 1 and {pos} {sign} Dxy * (1 - j / maxj) or {pos} {opposite} Dxy * (j == 1 and 0 or j) / maxj"
        )
        fields[25] = "0, delay / maxj"
        start = "delay * ((j - 1) / maxj - 1) - initial + 240"
        stop = "delay * (j / maxj - 1) - initial + 240"
        first = "initial - 240 + delay * (j - 2) / math.max(1, maxj - 1)"
        last = first.replace("j - 2", "j - 1")
    else:
        fields[30] += "delay = 2f;\n"
        if "delay_in" in source:
            fields[30] += "enter = R(-300, 100, 10) + delay;\nleave = R(-200, 140, 10) - 300"
            span = ""
        else:
            fields[30] += ("enter = 20mid2 + 300;\nleave = 20mid1 - 300" if "time_mid" in source
                           else "enter = 20li;\nleave = 20lo")
            span = " / math.max(1, maxj - 2)"
        start, stop = "enter + delay * (j - 1)", "enter + delay * j"
        first, last = (f"leave + 2 * delay * (j - {n}){span}" for n in (2, 1))
    fields[11] = (f"J == 1 and l.start_time + ({start}) or\n"
                  f"j == 1 and l.end_time - l.dur / 2 or l.end_time + ({first})")
    fields[12] = (f"J == 2 and l.end_time + ({last}) or\n"
                  f"j == maxj and l.start_time + l.dur / 2 or l.start_time + ({stop})")


def distill_split_clip(fields):
    if fields[29] not in ("curves( )", "triangles( )", "randoms( )"):
        return
    kind = "random" if fields[29] == "randoms( )" else fields[29].split("(")[0]
    source = fields[30]
    gap = "1.45" if kind == "curves" else "1.2"
    values = f"steps = 8;\ngap = {gap};\n"
    if fields[2] == "Translation Line":
        both = "replay( 3 )" in source
        incoming = '"preline"' in source
        values += "delay = 8f;\n"
        if both:
            fields[30] = values + "exit_gap = 1.2;\nspan = math.min(delay, l.dur / 2);\nreplay(3)"
            fields[26] = "J == 3 and 1 or steps"
            fields[11] = ("J == 3 and l.start_time + span or\n"
                          "(J == 1 and l.start_time or l.end_time - span) + span * (j - 1) / maxj")
            fields[12] = ("J == 3 and l.end_time - span or\n"
                          "J == 1 and l.start_time + span * j / maxj or l.end_time + (span * j / maxj - span)")
            fields[29] = (f'J < 3 and tag.split_clip("{kind}",\n'
                          'l.height * (J == 1 and gap * (1 - module) or exit_gap * module)) or ""')
        else:
            base = "l.start_time" if incoming else "l.end_time - span"
            hold = "l.start_time + span" if incoming else "l.start_time"
            end = "l.end_time" if incoming else "l.end_time - span"
            progress = "(1 - module)" if incoming else "module"
            fields[30] = values + "span = math.min(delay, l.dur);\nreplay(2)"
            fields[26] = "J == 2 and 1 or steps"
            fields[11] = f"J == 1 and {base} + span * (j - 1) / maxj or {hold}"
            last = "l.start_time + span * j / maxj" if incoming else "l.end_time + (span * j / maxj - span)"
            fields[12] = f"J == 1 and {last} or {end}"
            fields[29] = f'J == 1 and tag.split_clip("{kind}", gap * l.height * {progress}) or ""'
        return
    incoming = '"preline"' in source
    if incoming:
        offset = source.split('retime( "start2syl", ')[1].split(",")[0]
        fields[11] = "l.start_time + (J == 1 and offset + delay * (j - maxj) or offset)"
        fields[12] = "l.start_time + (J == 1 and offset + delay * (j - maxj + 1) or syl.start_time)"
        progress = "(1 - module)"
        visible = 1
    else:
        offset = source.split('retime( "syl2end", 0, ')[1].split(" )")[0]
        fields[11] = "J == 1 and l.start_time + syl.end_time or l.end_time + (offset + delay * (j - 1))"
        fields[12] = "l.end_time + (J == 1 and offset or offset + delay * j)"
        progress = "module"
        visible = 2
    suffix = source.split(r"\\clip(%s)", 1)[1].split('"', 1)[0]
    fields[26] = f"J == {3 - visible} and 1 or steps"
    fields[30] = values + f"delay = 1f;\noffset = {offset};\nreplay(2)"
    fields[29] = f'J == {visible} and tag.split_clip("{kind}", gap * l.height * {progress}) .. "{suffix}" or ""'


def distill_jump_clip(fields):
    tags = fields[29]
    grid = tags.startswith("shape.lmove( Lmoves[ j ]")
    if not grid and ("shape.jump(" not in tags or ", clips[" not in tags):
        return
    suffix = fields[30].rsplit("}", 1)[1]
    outgoing = "fx.dur - delay" in tags
    if "delay =" in fields[30]:
        times = "nil, fx.dur - delay, fx.dur" if outgoing else "nil, 0, delay"
    else:
        times = "rise, 0, fx.dur"
    if grid:
        fields[30] = fields[30].split("moves = {", 1)[0].rstrip(";\n")
        delta = "Dxy" if "Dxy =" in fields[30] else "dxy"
        bounds = "fx.pos_l - l.height / 2, fx.pos_t - l.height / 2 + off_y, syl.width + l.height, 2 * l.height"
        fields[29] = (
            f"shape.jump((-1) ^ j * {delta}, (-1) ^ ceil(j / 2) * {delta}, {times},\n"
            f"tag.clip({bounds}))" + tags.split(" .. moves[ j ]", 1)[1]
        )
    else:
        fields[30] = fields[30].split("clips = {", 1)[0] + (
            "pad = 10r;\nedge = val_height / 2 + pad;\n"
            "top = j == 1 and -edge or offy;\nbottom = j == 1 and offy or edge"
        )
        box = "fx.pos_l - pad, fx.pos_y + var.loop.top, fx.pos_r + pad, fx.pos_y + var.loop.bottom"
        head, tail = re.split(r", clips(?:\[[^]]+\])?\[ j \]", tags, maxsplit=1)
        movement = f"shape.jump(0, jump * (-1) ^ j, {times},\n{{{box}}})"
        if head.startswith("tag.only"):
            condition = "j == (syl.i - 1) % 2 + 1" if "syl.i" in head else "j == 2" if "j == 2" in head else "j == 1"
            if " .. " in head:
                movement += " .. " + head.split(" .. ", 1)[1].removesuffix(" )")
            movement = f'tag.only({condition}, {movement},\n"\\\\clip({box})")'
        fields[29] = movement + tail
    if "delay =" not in fields[30]:
        fields[30] += ";\nrise = 80"
    fields[30] += suffix


def distill_animated_clip(fields):
    if not fields[29].startswith("ani_clip( )"):
        return
    fields[26] = "2"
    fields[30] = (
        "jump = 20r;\noffy = 4r;\ndelay = 320;\npad = 10r;\n"
        "dy = j == 1 and -jump or jump;\n"
        "edge = val_height / 2 + pad;\n"
        "top = j == 1 and -edge or offy;\nbottom = j == 1 and offy or edge"
    )
    box = "fx.pos_l - pad, fx.pos_y + var.loop.top, fx.pos_r + pad, fx.pos_y + var.loop.bottom"
    path = (
        "shape.lmove({{0, 0, 0, var.loop.dy, 0, 0, 0, var.loop.dy, 0, 0}},\n"
        f"time_edges(delay, 2), nil, nil, {{{box}}})"
    )
    for part, condition in (("Top", "j == 1"), ("Bottom", "j == 2"), ("Alternate", "j == (char.i - 1) % 2 + 1")):
        if part in fields[1]:
            path = f'{condition} and {path} or\n"\\\\clip({box})"'
            break
    fields[29] = fields[29].replace("ani_clip( )", path)


def distill_asault(fields):
    key = fields[29]
    if key in ("Asault_line( )", "Asault_char( )"):
        fields[30], body = fields[30].split(key.split("(")[0] + " = function", 1)
        fields[30] = fields[30].rstrip()
    else:
        body = ""
    if "char.n - 2" in fields[30]:
        delay = fields[30].splitlines()[0]
        fields[30] = (
            f"{delay}\nspread = 150r;\nd2 = 100r;\n"
            "direction = 1 - 2 * (char.i - 1) / math.max(1, char.n - 2);\n"
            "d1 = spread * direction;\nd3 = d2 * direction"
        )
    if not body:
        return
    first, last = re.findall(r"return (.+)", body)
    intro, outro = ("- delay / 2", "+ delay / 2") if '"preline", -0.5 * delay' in body else ("+ delay", "+ delay")
    fields[11] = f"j == 1 and l.start_time {intro} or l.end_time - l.dur / 2"
    fields[12] = f"j == 1 and l.start_time + l.dur / 2 or l.end_time {outro}"
    fields[26] = "2"
    if key == "Asault_line( )":
        origin = first[first.index(r"\\org"):first.index(r"\\frx")]
        enter = r"\\move(fx.pos_x - d1, fx.pos_y, fx.pos_x, fx.pos_y)"
        first = f'(delay < 0 and "{enter}{origin}\\\\frx0\\\\fscxr1\\\\fad(200,0)" or\n{first})'
        last = f'delay < 0 and "{origin}\\\\fad(0,200)" or\n{last}'
    fields[29] = f"j == 1 and {first} or\n{last}"


def distill_timing(fields):
    if fields[1] == "Shape Inlines I Line":
        fields[11] = "l.start_time + R(math.min(600, math.max(0, l.dur - 1f)))"
    if fields[1] == "Tremor Multi":
        fields[30] = "span = math.min(400, l.dur / 3)"
        fields[29] = fields[29].replace("400", "span").replace("200", "span / 2")
    if fields[1] in {"tags functions Demo II", "tags functions Demo II A"}:
        fields[30] = "phase = math.min(1f, syl.dur / 4)"
        fields[29] = fields[29].replace("1f", "phase").replace("2f", "2 * phase")
    tags = fields[29].replace("shape.smove( mi_shape, 0, fx.dur - 300, 0, true )", "shape.smove(mi_shape, 0, fx.dur - 300, true)")
    if "shape.rmove3(" in tags:
        tags = re.sub(r"\{\s*0,\s*(\d+),\s*fx\.dur\s*-\s*\1,\s*fx\.dur\s*\}", r"time_edges(\1)", tags)
    if ", 80, sylchar.start_time, sylchar.end_time)" in tags:
        if "shape.jump(0, -30r," in tags:
            fields[30] += ";\njump = 30r"
            tags = tags.replace("shape.jump(0, -30r,", "shape.jump(0, -jump,")
        fields[30] = fields[30].rstrip(";\n") + (
            ";\nrise = 80;\n"
            'assert(rise > 0, "La subida debe durar más de 0 ms.");\n'
            "turn = math.min(rise, math.max(char.dur / 2, char.dur - 10));\n"
            "lift = jump * (turn / rise)"
        )
        tags = re.sub(r"(shape\.jump\(0, -?)jump\b", r"\1lift", tags)
        tags = tags.replace(", 80, sylchar.start_time,", ", turn, sylchar.start_time,")
        tags = tags.replace("sylchar.start_time + 80", "sylchar.start_time + turn")
        if fields[1] == "Jump Gyre fry III Char II":
            fields[30] += ";\nfall = math.max(turn, char.dur / 2)"
            tags = tags.replace("sylchar.start_time + 0.5 * char.dur", "sylchar.start_time + fall")
    if "sylchar.start_time + 120" in tags:
        fields[30] = (
            "rise = 80;\nhold = 40;\n"
            'assert(rise > 0, "La subida debe durar más de 0 ms.");\n'
            'assert(hold >= 0, "La pausa debe ser de 0 ms o más.");\n'
            "peak = math.min(rise, char.dur * 0.9);\nfall = math.min(rise + hold, char.dur * 0.9)"
        )
        tags = tags.replace("sylchar.start_time + 80", "sylchar.start_time + peak")
        tags = tags.replace("sylchar.start_time + 120", "sylchar.start_time + fall")
    if "sylchar.start_time + 80" in tags:
        tags = tags.replace("sylchar.start_time + 80", "sylchar.start_time + time_peak(80, char.dur)")
    if "$start + delay + 80" in tags:
        tags = tags.replace("$start + delay + 80", "$start + delay + time_peak(80, $end - $start)")
    for peak in ("2f", "80", "100", "120"):
        fall = rf"\\t\(\s*{peak},\s*fx\.dur,"
        back = rf"\)\(\s*0,\s*fx\.dur\s*-\s*{peak}\s*\)"
        if re.search(fall, tags) or re.search(back, tags):
            tags = re.sub(fall, rf"\\t(time_peak({peak}),fx.dur,", tags)
            tags = re.sub(rf"\\(td?)\(\s*0,\s*{peak},", rf"\\\1(0,time_peak({peak}),", tags)
            tags = re.sub(back, f")(0, fx.dur - time_peak({peak}))", tags)
    tags = tags.replace(r"\t(2f,0.5 * fx.dur,", r"\t(time_peak(2f, fx.dur / 2),fx.dur / 2,")
    fields[29] = tags


def distill_zigzag(fields):
    if fields[29].startswith("shape.lmove( posxy, times )"):
        fields[30] = fields[30].split("posxy =", 1)[0].rstrip(";\n")
        fields[29] = fields[29].replace(
            "shape.lmove( posxy, times )",
            "shape.lmove({{Dx, 0, 0.75 * Dx, Dy, 0.5 * Dx, -Dy, 0.25 * Dx, Dy, 0, 0,\n"
            "-0.25 * Dx, Dy, -0.5 * Dx, -Dy, -0.75 * Dx, Dy, -Dx, 0}}, time_edges(4 * delay, 4))"
        )
    elif fields[29].startswith(("shape.lmove( Agitation(", "shape.lmove( agitation(")):
        prefix, motion = re.split(r"[Aa]gitation = function", fields[30], maxsplit=1)
        end = "-Dx" if "fx.pos_x - 0.33 * Dx, fx.pos_y + Dy" in motion else "Dx"
        fields[30] = prefix + f"exit_x = {end}"
        fields[29] = (
            "shape.lmove({{-Dx, 0, -0.66 * Dx, Dy, -0.33 * Dx, -Dy, 0, 0,\n"
            "0.33 * exit_x, Dy, 0.66 * exit_x, -Dy, exit_x, 0}}, time_edges(delay, {0.33, 0.66})), "
            + fields[29].split(" ), ", 1)[1]
        )


def distill_jumps(fields):
    if "shape.lmove" not in fields[29]:
        return
    if fields[23:25] == ["fx.pos_x", "fx.pos_y"]:
        fields[29] = fields[29].replace("fx.move_x1", "fx.pos_x").replace("fx.move_y1", "fx.pos_y")
    jumps = {
        "0,2f,2f,fx.dur": ", 2f",
        "0,80,80,fx.dur": ", 80",
        "0,fx.dur/2,fx.dur/2,fx.dur": "",
        "0,delay/2,delay/2,delay": ", nil, 0, delay",
        "fx.dur-delay,fx.dur-delay/2,fx.dur-delay/2,fx.dur": ", nil, fx.dur - delay, fx.dur",
        "sylchar.start_time,sylchar.start_time+80,sylchar.start_time+80,sylchar.end_time":
            ", 80, sylchar.start_time, sylchar.end_time",
        "sylchar.start_time,sylchar.mid_time,sylchar.mid_time,sylchar.end_time":
            ", nil, sylchar.start_time, sylchar.end_time",
    }

    def distill(match):
        times = re.sub(r"\s+", "", match[3])
        if times not in jumps:
            return match[0]
        x, y = (re.sub(r"^-\s+", "-", v.strip().lstrip("+").strip()) or "0" for v in match.group(1, 2))
        return f"shape.jump({x}, {y}{jumps[times]})"

    tags = re.sub(
        r"shape\.lmove\(\s*\{\s*fx\.pos_x,\s*fx\.pos_y,\s*fx\.pos_x([^,{}]*),\s*fx\.pos_y([^,{}]*),"
        r"\s*fx\.pos_x,\s*fx\.pos_y\s*\},\s*\{([^{}]+)\}\s*\)", distill, fields[29])
    fields[29] = re.sub(r"\{\s*0,\s*(delay|10f|200|300),\s*fx\.dur - \1,\s*fx\.dur\s*\}", r"time_edges(\1)", tags)


def distill_rotation(fields):
    fields[26] = "2"
    fields[30], body = fields[30].split("SNSD = function", 1)
    fields[30] = fields[30].rstrip(";\n")
    phases = re.findall(r'retime\( "(\w+)", (.*?), (.*?) \)', body)
    first, x, y = phases[0]
    intro = (
        r'"\\move(fx.pos_x + Dxy * (-1)^j,fx.pos_y - Dxy * (-1)^j,fx.pos_x,fx.pos_y,800,1000)'
        r'\\alpha255\\frzo180\\fscxyr0.6\\t(0,800,0.6,\\frz720\\fscxyr1\\3a0)\\t(800,1000,\\alpha0)"'
        r' .. tag.only(j == 1, "\\t(1000,1000,\\alpha255)")'
    )
    outro = (
        r'"\\move(fx.pos_x,fx.pos_y,fx.pos_x - Dxy * (-1)^j,fx.pos_y + Dxy * (-1)^j,fx.dur - 1000,fx.dur - 800)"'
        r' .. tag.only(j == 1, "\\alpha255\\te(1000,1000,\\alpha0)") .. '
        r'"\\te(800,1000,\\1a255)\\te(0,1000,0.6,\\frzo-720\\fscxyr0.75\\3a255)\\te(0,200,\\alpha255)"'
    )
    if first == "start2syl":
        fields[11:13] = [f"l.start_time + ({x})", "l.start_time + syl.start_time"]
        fields[29] = intro
    elif first == "syl2end":
        fields[11:13] = ["l.start_time + syl.end_time", f"l.end_time + ({y})"]
        fields[29] = outro
    else:
        fields[30] += f";\noffset = {x};\nreplay(2)"
        fields[11] = "l.start_time + (offset + (J - 1) * 0.5 * l.dur)"
        fields[12] = "l.start_time + (offset + (J == 1 and 0.5 * l.dur or l.dur + 400))"
        fields[29] = f"J == 1 and {intro} or\n{outro}"


def distill_lightning(fields):
    result = fields[28]
    if result == "light( )":
        mode = "symmetric" if "R( -0.5 * Maxy" in fields[30] else "broken"
        fields[30] = "minimum = 10r;\nmaximum = 80r;\namplitude = 15r;\nthickness = 1.4"
        fields[28] = f'shape.origin(shape.lightning(2 * xres, minimum, maximum, amplitude, thickness, "{mode}"))'
    elif "var.loop.thunder(" in result:
        prefix = fields[30].partition("end;\n")[2]
        limit = 15 if prefix else 20
        fields[30] = (f"minimum = 8r;\nmaximum = {limit}r;\namplitude = 15r;\nthickness = 2")
        length = "math.max(1, l.width)"
        rotate = "shape.rotate" in result
        if rotate:
            length = "80"
        if prefix:
            fields[30] += (f";\n{prefix};\nslope = math.max(0.001, abs(sin(rad(A1))));\n"
                           "low = math.min(minimum, maximum * ratio);\nhigh = math.max(minimum, maximum * ratio)")
            length = "math.max(1, math.min(ceil(abs(fx.pos_y) / slope), math.distance(xres, yres)))"
        steps = "low, high, amplitude * ratio" if prefix else "minimum, maximum, amplitude"
        path = f"shape.lightning({length}, {steps}, thickness)"
        if rotate:
            path = f"shape.rotate({path}, R(80, 100))"
        fields[28] = f"shape.origin({path})"
    elif result == "tdr( )":
        fields[30] = ("delay = 80;\nstep = 60;\nreach = 0.42;\namplitude = 6r;\nthickness = 2r;\n"
                      "span = math.min(delay, syl.dur);\nlength = reach * math.distance(syl.width, syl.height)")
        fields[11] = "l.start_time + syl.start_time + (j == 1 and 0 or R(syl.dur - span))"
        fields[12] = "fx.start_time + (j == 1 and syl.dur or span)"
        fields[26] = "syl.dur / step"
        fields[28] = ('j == 1 and shape.circle or\n'
                      'shape.origin(shape.lightning(length, 8r, 20r, amplitude, thickness, "constant"))')
        fields[29] = (r'j == 1 and "\\bs0\\fscxy40r\\blur12\\1a64" or ' "\n"
                      r'"\\bs0.4r\\blur2\\frR(10,360,10)\\frtR(10,360,10)"')


def distill_track(fields):
    if fields[29] == "circles( )":
        fields[30] = ("steps = 8;\nsize = 8;\nstep = 2f;\n"
                      "span = math.min(steps * step, l.dur);\nreplay(2)")
        fields[11] = "l.start_time + (J == 1 and span * (j - 1) / maxj or span)"
        fields[12] = "J == 1 and l.start_time + span * j / maxj or l.end_time"
        fields[26] = "J == 2 and 1 or steps"
        fields[29] = 'J == 1 and tag.scatter_clip(shape.circle, size, module) or ""'
    elif fields[28].startswith("Hiraganas("):
        drawings = fields[30].split("local Hiras = ", 1)[1].split("\n\tlocal Shpx", 1)[0]
        fields[30] = "pad = 120r;\ngap = 12r;\nextra = 36r;\nHiras = " + drawings
        fields[28] = "shape.row(Hiras, l.width + pad, gap, extra)"
    elif "Ang( l.width / 100r, 0.02 )" in fields[29]:
        fields[30] = "angle = 0.02;\nperiod = 720;\nturns = tag.oscill_fr(angle, l.width / 100r, module1)"
        fields[29] = fields[29].split(", Ang(", 1)[0] + ",\nvar.loop.turns[4], tag.oscill(fx.dur, period, var.loop.turns)"
    elif "var.loop.Rec(" in fields[23]:
        fields[30] = (
            "descent = 2.8;\nborder = 0.5;\n"
            "w = syl.width;\nh = syl.height - descent * l.descent;\n"
            "vertical = R(2) == 1;\n"
            'assert(type(vertical) == "boolean", "Usa true o false en vertical.");\n'
            "dx = vertical and border * w * (-1)^R(2) or Rs(80 * w) / 200;\n"
            "dy = vertical and Rs(80 * h) / 200 or border * h * (-1)^R(2)"
        )
        fields[23:25] = ["fx.pos_x + var.loop.dx", "fx.pos_y + var.loop.dy"]
    elif "clipfx( )" in fields[29]:
        layers = re.findall(r'format\( ("[^"]+"), clipfx\( \)(.*?) \)', fields[29])
        prefix = fields[30].partition("end;\n")[2]
        fields[30] = ((prefix + ";\n" if prefix else "") +
                      f"step = 1f;\nrise = 50r;\nreplay({len(layers)})")
        fields[26] = "l.dur / step"
        fields[11] = "l.start_time + l.dur * (j - 1) / maxj"
        fields[12] = "l.start_time + l.dur * j / maxj"
        path = "shape.displace(shape.circle, l.left + l.width * module, l.middle - rise)"
        branches = []
        for i, (tags, scale) in enumerate(layers, 1):
            condition = f"J == {i} and " if i < len(layers) else ""
            branches.append(f"{condition}format({tags}, {path}{scale})")
        fields[29] = " or\n".join(branches)
    elif fields[29].startswith("gradient( )"):
        fields[30] = "hue = 8;\nsaturation = 0.8"
        fields[29] = r'"\\1c" .. color.HSV_to_RGB(hue * char.i, saturation, 1), "\\fad(200,200)"'
    elif fields[29].startswith("wordfx( )"):
        fields[26] = "R(ceil(word.n / 2)) == 1 and 2 or 1"
        fields[30] = ('radius = 15r;\nblur = 2.4;\nshade = "&HF1AD90&";\n'
                      'assert(radius >= 0, "El radio debe ser mayor o igual a 0.")')
        fields[29] = (r'j < maxj and shape.rmove2(radius) .. "\\bord0\\blur(blur)\\1c(shade)" or "", '
                      r'"\\fad(200,200)"')


def distill_flashing(fields):
    phase = fields[0]
    frames = re.findall(r'return format\( "(.+?)%s"', fields[30])
    strips = []
    for frame in frames:
        frame = frame.replace("2f,2f", "step,step").replace("0.65 * l.height", "height * l.height")
        frame = frame.replace("fx.pos_y + 2r", "fx.pos_y + offset")
        gradient = ("shape.strip(ceil((l.width + glow) / 2), {255, 0, 255}, {12, 2, 12})"
                    if "bord" in frame else "shape.strip(ceil((l.width + flash) / 2), {250, 92, 250})")
        strips.append(f'"{frame}" .. {gradient}')
    settings = (
        "flash = 260r;\nglow = 120r;\noffset = 2r;\nheight = 0.65;\ndelay = 2f;\n"
        'assert(delay > 0, "La duración del destello debe ser positiva.");\n'
        'assert(height > 0, "La altura de la franja debe ser positiva.");\n'
    )
    if phase == "TLfx":
        settings += (
            "step = math.min(delay, l.dur / 7, math.max(0, l.dur - 10) / 6);\n"
            "times = step > 0 and {l.start_time, l.start_time + 2 * step, l.start_time + 3 * step,\n"
            "    l.end_time - 3 * step, l.end_time - 2 * step, l.end_time} or {l.start_time, l.end_time}"
        )
        strips.insert(2, "line.text_stripped")
        output = "#times == 2 and line.text_stripped or\n" + choose("j", strips)
    elif phase == "LIfx":
        settings += (
            "step = delay;\n"
            "first = l.start_time - step;\nlast = l.start_time + syl.start_time;\n"
            "times = syl.i == 1 and table.numbers({l.start_time - 4 * step, l.start_time - 2 * step, first, last}, 4)\n"
            "    or table.numbers({first, last}, 2)"
        )
        output = "syl.i > 1 and syl.text or\n" + choose("j", strips + ["syl.text"])
    else:
        settings += (
            "step = delay;\n"
            "first = l.start_time + syl.end_time;\nlast = l.end_time + step;\n"
            "times = syl.i == syl.n and table.numbers({first, last, l.end_time + 2 * step, l.end_time + 4 * step}, 4)\n"
            "    or table.numbers({first, last}, 2)"
        )
        output = choose("j", ["syl.text"] + strips)
    fields[11], fields[12], fields[26] = "times[math.min(j, #times)]", "times[math.min(j + 1, #times)]", "#times - 1"
    fields[28], fields[30] = output, settings


def distill_shigatsu(fields):
    phase = fields[0]
    translation = phase == "TLfx"
    delay = re.search(r"Shigatsu\(\s*(\d+)", fields[29])[1]
    steps = re.findall(r'\[ \d+ \] = "([^"]+)"', fields[30])
    origin = "l.start_time"
    stop = "l.end_time"
    times = []
    tags = []
    if phase != "LOfx":
        shift = "+ delay" if translation else "- delay"
        times.extend([f"{origin} - 20f {shift}", f"{origin} - 10f {shift}"])
        prefix = r"\\shad0\\blur3" if translation else r"\\blur3\\shad0"
        tags.extend([
            r'format("\\bord1r\\shad0\\move(%s,%s,%s,%s,0,%s)", fx.pos_x, fx.pos_y + far, fx.pos_x, fx.pos_y + near, 10f) .. "' + "".join(steps[:10]) + '"',
            f'format("{prefix}' + r'\\t(0,10f,\\blur0)\\move(%s,%s,%s,%s,0,%s)", fx.pos_x, fx.pos_y + near, fx.pos_x, fx.pos_y, 10f)',
        ])
    times.append({
        "LIfx": "l.start_time + syl.start_time",
        "LOfx": "l.start_time + syl.end_time",
        "TLfx": "l.start_time + l.dur / 2",
    }[phase])
    if phase != "LIfx":
        shift = "- delay - 180" if translation else "+ delay"
        times.extend([f"{stop} + 10f {shift}", f"{stop} + 20f {shift}"])
        tags.extend([
            r'format("\\te(0,10f,\\blur3)\\move(%s,%s,%s,%s,%s,%s)", fx.pos_x, fx.pos_y, fx.pos_x, fx.pos_y - near, fx.dur - 10f, fx.dur)',
            r'format("\\bord1r\\shad0\\move(%s,%s,%s,%s)\\fad(0,120)", fx.pos_x, fx.pos_y - near, fx.pos_x, fx.pos_y - far) .. "' + "".join(steps[-10:]) + '"',
        ])
    fields[11], fields[12], fields[26] = "times[math.min(j, #times)]", "times[math.min(j + 1, #times)]", "#times - 1"
    fields[29] = choose("j", tags)
    fields[30] = (
        f"delay = {delay};\nheight = 70r;\nsettle = 8r;\n"
        "direction = (-1)^val_i;\nfar = height * direction;\nnear = settle * direction;\n"
        f"times = {{{', '.join(times)}}}"
    )


def distill_halves(fields):
    key = fields[29].removesuffix("( )")
    if key not in {"delay_move", "twister_char", "twister_char2", "distort_clip", "helical_char", "Abyss"}:
        return
    settings, body = fields[30].split(f"{key} = function", 1)
    phase = "J" if "replay(" in body else "j"
    fields[26] = "4" if key == "distort_clip" else "2"
    parts = re.findall(r'return (?:format\( )?("[^"]+")', body)
    for i, item in enumerate(re.findall(r"\n\s*(tag\.(?:clip|only)\( .*? \))\n", body)):
        parts[i] = parts[i].replace("%s", f'" .. {item} .. "')
    tags = f"{phase} == 1 and {parts[0]} or\n{parts[1]}"
    if key == "delay_move":
        fields[30] = ("lead = 8f;\ntail = 6f;\npad = 3f;\ndelay = 6f;\n"
                      "span = math.min(delay, l.dur / 4)")
        fields[11] = "l.start_time + (j == 1 and math.min(l.dur / 4, R(0, lead, 1f) - pad) or l.dur / 2)"
        fields[12] = "l.end_time - (j == 2 and math.min(l.dur / 4, R(0, tail, 1f) - pad) or l.dur / 2)"
        fields[29] = tags.replace("6f", "span")
        return
    offset = re.search(r'retime\( "preline", (.+?), ', body)[1]
    if key == "Abyss":
        settings = re.search(r"local (delay = .+)", body)[1] + ";\nstep = 2f;\nDy = 4r;\nbeat = math.min(step, l.dur / 14)"
        tags = re.sub(r"\b(\d+)f\b", lambda m: "beat" if m[1] == "2" else f"{int(m[1]) // 2} * beat", tags)
        tags = tags.replace("4r", "Dy")
    else:
        if key != "distort_clip":
            settings += f"offset = {offset};\n"
            offset = "offset"
        if key.startswith("twister"):
            settings += "delay = 800;\nturn = math.min(delay, l.dur / 2);\nslide = 0.75 * turn"
            tags = tags.replace("600", "slide").replace("800", "turn")
        else:
            delay = "delay1" if key == "distort_clip" else "delay"
            settings += f"span = math.min({delay}, l.dur / 2)"
            tags = tags.replace(delay, "span")
    fields[30] = settings + (";\nreplay(2)" if phase == "J" else "")
    fields[11] = f"l.start_time + ({offset} + ({phase} - 1) * l.dur / 2)"
    fields[12] = f"l.start_time + ({offset} + {phase} * l.dur / 2)"
    fields[29] = tags


def distill_crossing(fields):
    star = fields[1].startswith("Star ")
    reach = "120r" if star else "150r"
    values = "Size = 64r;\nspeed = 0.32;\n" if star else ""
    fields[30] = (
        values + f"reach = {reach};\nlead = 300;\nfade = 160;\n"
        'assert(lead > 0 and fade >= 0, "Usa una duración positiva y un fundido desde cero.");\n'
        "replay(3);\n"
        "fxgroup = J == 2 or J == 1 and syl.i == 1 or J == 3 and syl.i == syl.n;\n"
        "dx = J == 1 and -reach or J == 3 and syl.widtht or 0;\n"
        "end_x = J == 1 and 0 or syl.widtht + (J == 3 and reach or 0)"
    )
    fields[17] += " - syl.prespacewidth"
    fields[11] = "l.start_time + (J == 1 and syl.start_time - lead or J == 2 and syl.start_time or syl.end_time)"
    fields[12] = "l.start_time + (J == 1 and syl.start_time or J == 2 and syl.end_time or syl.end_time + lead)"
    if star:
        fields[30] += (
            ';\nassert(Size > 0, "El tamaño de la estrella debe ser positivo.");\n'
            "first = -speed*syl.start_time;\nlast = -speed*syl.end_time;\n"
            "rotation = J == 1 and first-360 or J == 2 and first or last;\n"
            "finish = J == 1 and first or J == 2 and last or last+360"
        )
        fields[23] = "fx.pos_l + dx - (J == 1 and 0 or Size/2), fx.pos_l + end_x - Size/2"
        fields[29] = r'"\\bord6r\\shad0\\blur1.2\\fr(rotation)\\frt(finish)"'
    else:
        fields[23] = "fx.pos_x + dx, fx.pos_x + end_x"
        fields[29] = fields[29].removesuffix(", fx_fad")
    fields[29] += r', J == 1 and "\\fad(fade,0)" or J == 3 and "\\fad(0,fade)" or ""'


def distill_ghost(fields):
    if fields[1] in ("Ghost Line preline Clips", "Ghost Line postline Clips"):
        fields[30] = "delay = 4f;\nreplay(3)"
        fields[11] = fields[11].replace("maxj - J", "maxJ + 1 - J").replace("J - maxj", "J - maxJ - 1")
        fields[29] = fields[29].removeprefix("replay( 3 ), ")
        return
    if fields[1] == "Ghost Multi HL":
        fields[30] = (
            "radius = 12r;\nstep = 1.75f;\ntail = 100;\n"
            'assert(radius >= 0 and tail >= 0, "El radio y la duración de salida deben ser cero o positivos.")'
        )
        fields[12] = "l.start_time + syl.end_time + (j == 3 and tail or 0)"
        fields[26] = "3"
        fields[29] = (
            r'j == 1 and "" or j == 2 and shape.rmove(radius, nil, 0, fx.dur, 1, {step}) .. ' "\n"
            r'"\\fscxyr1.72~\\1a160\\bs0\\1c&HFFFFFF&\\blur0.8" or' "\n"
            r'"\\fscxyr1.45\\bs0\\blur3.8\\1a45\\1cSC1\\t(\\fscxyr1\\1cTC1\\blur1.5)\\fad(0,tail)"'
        )
        return
    if fields[29] == "ghost_shake( )":
        offset = re.search(r'retime\( "preline", (.+?), ', fields[30])[1]
        fields[30] = (f"delay = 8f;\nradius = 20r;\nstep = 4f;\noffset = {offset};\n"
                      'assert(radius >= 0, "El radio debe ser mayor o igual a 0.");\n'
                      "span = math.min(delay, l.dur / 2)")
        fields[11] = "l.start_time + (offset + (j - 1) * l.dur / 2)"
        fields[12] = "l.start_time + (offset + j * l.dur / 2)"
        fields[26] = "2"
        fields[29] = (r'j == 1 and shape.rmove(radius, radius, 0, span, 1, {step}) .. "\\fad(200,0)" or' "\n"
                      r'shape.rmove(radius, radius, fx.dur - span, fx.dur, 1, {step}) .. "\\fad(0,200)"')
        return
    if not fields[29].startswith(("mi_leadin( )", "mi_leadout( )")):
        return
    incoming = "mi_leadin" in fields[29]
    prefix = fields[30].split("mi_lead", 1)[0]
    fields[30] = (prefix + "radius = 15r;\nblur = 1.8;\nlead = 200;\ntail = 240;\n"
                  'assert(radius >= 0, "El radio debe ser mayor o igual a 0.")')
    moving = "j < maxj" if incoming else "j > 1"
    if incoming:
        fields[11] = "l.start_time + (delay + 1f * (j - maxj) - lead)"
        fields[12] = "j < maxj and fx.start_time + lead + tail or l.start_time + syl.start_time"
    else:
        fields[11] = "j == 1 and l.start_time + syl.end_time or l.end_time + (delay + 1f * (j - 2) - lead)"
        fields[12] = "j == 1 and l.end_time + delay or fx.start_time + lead + tail"
    fields[22] = f"{moving} and 1 or 0"
    fields[26] = "4"
    fields[29] = (f"{moving} and shape.rmove(radius) .. "
                  r'"\\bs0\\blur(blur)\\1c(tag.ipol(1m, color1, color2))" or "",' "\n" + fields[29].split(", ", 1)[1])


def distill_center(fields):
    source = fields[30]
    if fields[29] == "Clips( )":
        parts = re.findall(r'\[ \d \] = ("[^"]+")', source)
        fields[30] = "margin = 10r;\nspeed = 0.28;\ndelay = math.min(speed * l.width, l.dur / 2)"
        fields[29] = choose("j", parts).replace("10r", "margin")
        fields[26] = "2"
    elif fields[29] == "move_line( )":
        reverse = "true" if fields[1].endswith(" II") else "false"
        fields[30] = (
            f"reverse = {reverse};\nmargin = 5r;\nspeed = 0.45;\n"
            'assert(type(reverse) == "boolean", "Usa true o false en reverse.");\n'
            "delay = math.min(speed * l.width, l.dur / 2);\nreplay(2)"
        )
        fields[11] = "l.start_time + (J - 1) * l.dur / 2"
        fields[12] = "l.start_time + J * l.dur / 2"
        fields[26] = "2"
        fields[29] = (
            r'(J == 1 and "\\move(x+(-1)^(j-1)*l.width/2,y,x,y,0,delay)" or' "\n"
            r'"\\move(x,y,x+(reverse and -1 or 1)*(-1)^(j-1)*l.width/2,y,fx.dur-delay,fx.dur)") ..' "\n"
            r'(((J == 1 and reverse) ~= (j == 1)) and "\\clip(l.left-margin,l.top,l.center,l.bottom)" or' "\n"
            r'"\\clip(l.center,l.top,l.right+margin,l.bottom)")'
        )
    elif fields[29] == "iclip_center( )":
        tags = re.findall(r'return format\( "(.+?)",', source)
        for i, move in enumerate(("x+l.width/2,y,x,y,0,delay", "x,y,x+l.width/2,y,fx.dur-delay,fx.dur")):
            tags[i] = '"' + tags[i].replace("%s,%s,%s,%s,%s,%s", move).replace("6r", "margin") + '"'
        fields[30] = "speed = 0.4;\nmargin = 6r;\ndelay = math.min(speed * l.width, l.dur / 2)"
        fields[11] = "l.start_time + (j - 1) * l.dur / 2"
        fields[12] = "l.start_time + j * l.dur / 2"
        fields[26] = "2"
        fields[29] = choose("j", tags)
    elif fields[28] == "my_shape( )":
        tags = re.findall(r'\[ \d \] = "([^"]+)"', source)
        fields[30] = (
            "stroke = 3r;\nheight = 1.1;\npad = 2r;\n"
            'assert(stroke > 0 and height > 0, "El grosor y la altura deben ser positivos.");\n'
            'Size = word.width + aegisub.width(" ");\nw = Size + pad;\nh = height * l.height;\nedge = math.round(stroke, 2);\n'
            "color1 = color.random();\ncolor2 = color.random()"
        )
        fields[28] = (
            'format("m 0 %s l 0 0 l %s 0 l %s %s l %s %s l %s %s l %s %s l %s %s",\n'
            "    h, w, w, h, w-stroke, h, w-stroke, edge, edge, edge, edge, h)"
        )
        fields[29] = fields[29].split(", table.op", 1)[0] + ', "' + "".join(tags).replace("3r", "stroke") + '"'
    elif fields[29] == "movie( )":
        down = "true" if "+ 2 * l.height" in source else "false"
        fields[30] = (
            f"down = {down};\ndelay = 1f;\ntravel = 6f;\n"
            'assert(type(down) == "boolean", "Usa true o false en down.");\n'
            'assert(delay >= 0 and travel > 0, "El retraso debe ser cero o positivo y el movimiento debe tener duración positiva.");\n'
            "next_line = l.i < l.n and linefx[line_subindex[l.i+1]];\n"
            "lag = math.min(delay, l.dur / (char.n + 1)) * char.i;\n"
            "delta = down and l.height or -l.height;\n"
            "finish = l.i < l.n and math.max(l.end_time, next_line.end_time + next_line.posttime) or l.end_time;\n"
            "turn = math.max(0, math.min(l.dur + l.posttime, finish - l.start_time) - lag);\n"
            "onset = math.max(0, turn - travel)"
        )
        fields[11] = "l.start_time + lag"
        fields[12] = "finish"
        fields[29] = (
            "next_line and (shape.lmove({x, y, x, y+delta, x, y+2*delta},\n"
            "    {onset, turn, math.max(turn, fx.dur-travel), fx.dur}) ..\n"
            "    tag.clip(fx.pos_l, down and fx.pos_b+l.height or fx.pos_t-2*l.height, l.width, l.height):replace('clip', 'iclip') ..\n"
            r'    format("\\t(%s,%s,\\alpha128)", onset, turn)) or' "\n"
            "shape.lmove({x, y, x, y+delta}, {math.max(0, fx.dur-travel), fx.dur})"
        )


def distill_sweeps(fields):
    source = fields[30]
    if fields[28] in {"Count( )", "Count2( )"}:
        reverse = "true" if "Count2" in fields[28] else "false"
        fields[30] = f"reverse = {reverse}"
        fields[28] = "text.percent(reverse)"
    elif fields[28] in {"BarLR( Dur )", "BarRL( Dur )"}:
        reverse = "true" if "BarRL" in fields[28] else "false"
        fields[30] = (
            f"reverse = {reverse};\nthickness = 6r;\nspeed = 6;\n"
            'assert(speed > 0, "La velocidad debe ser positiva.");\n'
            "Dur = math.max(1, l.width) / speed"
        )
        fields[23] = "reverse and fx.pos_r or fx.pos_l"
        fields[28] = "shape.sweep(4, Dur, l.width, thickness, reverse)"
    elif "TextLR( )" in fields[28]:
        fields[30] = "delay = 5f;\nwidth = 100"
        fields[28] = "j == 1 and syl.text or text.sweep(syl.text, delay, width, false)"
        fields[29] = fields[29].replace("5f", "delay")
    elif "capsule( )" in fields[28]:
        fields[30] = (
            "height = 1;\n"
            'assert(height > 0, "La altura de la cápsula debe ser positiva.");\n'
            "diameter = height * l.height"
        )
        fields[28] = 'j == 1 and graph.banner(l.width + diameter, diameter, "()") or line.text_stripped'
    elif fields[28] == "Bar( )":
        fields[30] = (
            "offset = 25r;\ncurve = 142r;\nscale = 1.41;\n"
            'assert(curve > 0, "La curvatura debe ser positiva.");\n'
            "w = 2 * offset + l.width * scale;\n"
            'assert(w > 0, "El ancho calculado de la barra debe ser positivo.");\n'
            "dy = w / curve"
        )
        fields[28] = (
            'shape.origin(format("m 0 0 l 3 20 b %d %d %d %d %d 20 l %d 0 b %d %d %d %d 0 0 ",\n'
            "    w/3, 20-dy, 2*w/3, 20-dy, w, w+3, 2*w/3, -dy, w/3, -dy))"
        )
    elif fields[29] == "shines( )":
        fields[26] = "32"
        fields[30] = (
            "angle = 0.75;\ndistance = 10000r;\nblur = 2.6;\n"
            "sector = ceil(4 * j / maxj);\n"
            "progress = (j - 1 - floor((sector - 1) * maxj / 4)) / math.max(1, maxj - 1)"
        )
        fields[29] = (
            r'"\\bs0\\1c&HFFFFFF&\\blur(blur)\\org(syl.center+distance*(-1)^ceil(2*j/maxj),syl.middle-distance)'
            r'\\fr(angle * var.loop.progress * (-1)^var.loop.sector)\\1a" .. tag.ipol(1m, "&HAE&", "&HD0&", var.loop.progress) .. '
            r'"\\fscx(l.scale_x*(1-2.6*var.loop.progress))\\fscy(l.scale_y*(1-2.6*var.loop.progress))\\t(\\fr0\\fscxyr1)"'
        )
    elif "rotation = function" in source:
        name = "Ang" if "Ang = rotation" in source else "my_angles"
        initial, velocity = ("Rs(360)", "0.24") if name == "Ang" else ("0", "0.14")
        fields[30] = (
            source.split("rotation = function", 1)[0] +
            f"speed = {velocity};\n{name} = var.line and var.line.{name} or math.syllable_angles(speed, {initial})"
        )


def distill_masks(fields):
    translated = fields[0] == "TLfx"
    if fields[28] == "Mask( )":
        unit = "line" if translated else "syl"
        low, high, x = (15, 20, "0.5") if translated else (2, 4, "0.4")
        fields[26] = "2 + R(ceil(minimum), ceil(maximum))"
        fields[30] = (
            f"minimum = {low - 2};\nmaximum = {high - 2};\nspread = {x};\nrise = 0.3;\nscale = 1.2;\n"
            'assert(minimum >= 0 and maximum >= 0, "Las cantidades de luces deben ser cero o positivas.");\n'
            'assert(scale > 0, "La escala de la máscara debe ser positiva.");\n'
            f"dx = spread * {unit}.width;\ndy = rise * {unit}.height"
        )
        base = r'"{\\pos(syl.center,syl.middle)\\bs0\\1cTC1"'
        if translated:
            base = r'format("{\\pos(%s,%s)\\bs0\\1c%s", line.center, line.middle, text.color1)'
        pos = (r'format("{\\pos(%s,%s)\\bs0", line.center + Rs(dx), line.middle + Rs(dy))'
               if translated else r'"{\\pos(syl.center + Rs(dx),syl.middle + Rs(dy))\\bs0"')
        radius = "R(16, 42)" if translated else "Rr(16, 42)"
        fields[28] = (
            f"j == 1 and {base} .. text.to_clip() .. " + r'"\\p1}" .. '
            f"shape.size(shape.rectangle, scale * {unit}.width, scale * {unit}.height) or\n"
            f"j < maxj and {pos} .. " +
            r'format("\\1c%s\\blur%s%s\\p1}", color.interpolate(Rc(0, 0.6), "&H0000FF&", "&H000000&"), Rd(4, 10), text.to_clip()) .. '
            f"shape.size(shape.circle, {radius}) or\n" + r'"{\\1a&HFF&}" .. ' +
            ("line.text_stripped" if translated else "syl.text")
        )
        return
    timed = fields[28].startswith("Mask3(")
    prefix = fields[30].split("Mask3 =", 1)[0] if timed else ""
    fields[26] = "3"
    fields[30] = (
        prefix + "lights = 17;\ntransparency = 65;\nscale = 1.2;\nDx = 50;\nDy = 12;\n"
        'assert(scale > 0, "La escala de la máscara debe ser positiva.");\n'
        'assert(Dx >= 0 and Dy >= 0, "Las distancias Dx y Dy deben ser cero o positivas.");\n'
        f"layout = {{x=Dx, y=Dy, scale={str(not translated).lower()}}}"
    )
    base = r'color.set(times, colors, "\\1c")' if timed else r'"\\1c" .. shape.color1'
    shading = (r'color.set(times, color.interpolate(Rc(0, 1), colors, "&H000000&"), "\\1c")'
               if timed else "{shape.color1, shape.color3}")
    edge = r"\\bs~" if translated else r"\\bord~\\shad0"
    fields[28] = (
        'j == 1 and "{" .. text.to_clip() .. ' + base +
        r' .. "\\fscx(scale * l.width)\\fscy(scale * l.height)\\p1}" .. shape.rectangle or' "\n"
        f"j == 2 and text.highlights(ceil(lights), transparency, {shading}, layout) or\n"
        r'"{\\1a&HFF&' + edge + '}" .. line.text_stripped'
    )


def distill_akanesasu(fields):
    translation = fields[0] == "TLfx"
    entering = fields[0] != "LOfx"
    leaving = fields[0] != "LIfx"
    final = {
        "LIfx": r'"{\\134a255\\t(span,span,\\134a~)}" .. syl.text',
        "LOfx": r'"{\\te(span,span,\\134a255)}" .. syl.text',
        "TLfx": r'"{\\blur2\\alpha255\\t(span,span,\\alpha40)\\te(span,span,\\alpha255)}" .. line.text_stripped',
    }[fields[0]]
    step = "math.min(interval, l.dur/(2*rounds+1))" if translation else "interval"
    active = "J < maxJ" + ("" if translation else " and syl.i == 1")
    fields[30] = (
        "passes = 5;\ninterval = 2f;\nsize = 0.6;\nspread = 1.32;\n"
        'assert(passes >= 1 and passes < 100000, "Usa entre 1 y 99 999 pasadas.");\n'
        'assert(interval > 0 and size > 0 and spread > 0, "El intervalo y los tamaños deben ser positivos.");\n'
        "rounds = ceil(passes);\nreplay(rounds + 1);\n"
        f"step = {step};\nspan = step*rounds;\na = step*(J-1);\nb = step*J;\n"
        f"active = {active};\n"
        'assert(type(active) == "boolean", "Usa true o false en active.");\n'
        "tile = active and math.max(1, R(size*l.height, spread*l.height)) or 1;\n"
        "origin_y = active and l.top + R(0.5*l.height) or 0;\n"
        "count = math.max(1, ceil(l.width/tile));\norigin_x = l.center - tile*count/2"
    )
    if entering and not translation:
        fields[11] = "l.start_time - span - step"
    if leaving and not translation:
        fields[12] = "l.end_time + span + step"
    fields[26] = "J == maxJ and 1 or active and 2*count or 0"

    def blink(show, hide):
        prefix = hide
        if entering:
            prefix += rf"\\t(a,a,{show})\\t(b,b,{hide})"
        if leaving:
            prefix += rf"\\te(b,b,{show})\\te(a,a,{hide})"
        return prefix

    block = blink(r"\\1aR(40,150)", r"\\1a255")
    mask = blink(r"\\13a~\\4a150", r"\\134a255")
    pos = "" if translation else r"\\pos(l.center,fx.pos_y)"
    fields[28] = (
        f"J == maxJ and {final} or\n"
        'Rf(1, 7, (j % count)*J*3 - 10*J) >= 5 and "" or\n'
        r'j <= count and "{\\an7\\pos(origin_x+(j-1)*tile,origin_y)\\bs0\\blur1.1\\1c" ..' "\n"
        r'color.interpolate(Rc(0.7, 1), "&HFFFFFF&", "&H000000&") .. "\\fscxy(tile)' + block +
        r'\\p1}" .. shape.rectangle or' "\n"
        '"{' + pos + r'\\clip(origin_x+(j-count-1)*tile,origin_y,origin_x+(j-count)*tile,origin_y+tile)' +
        r'\\xshadRdrs(2)\\yshadRdrs(2)\\4cR()\\blur3.2' + mask + '}" .. line.text_stripped'
    )


def distill_bands(fields):
    fields[30] = (
        "spacing = 40;\ninterval = 80;\n"
        'assert(spacing > 0, "La separación de las barras debe ser positiva.");\n'
        "distance = syl.i < syl.n and line.syl[syl.i + 1].left - syl.left or syl.width;\n"
        "width = distance > 0 and distance or math.max(1, syl.width);\n"
        "count = ceil(width/spacing);\nband = width/count;\n"
        r'ranges = {"\\fscyR(10,30)", "\\fscyR(5,35)", "\\fscyR(12,24)", "\\fscyR(10,80)", "\\fscyR(40,100)"}'
    )
    fields[26] = "count"
    fields[28] = (
        r'"{\\an1\\pos(syl.left+(j-1)*band,syl.bottom)\\fscx(band)\\fscyR(5,15)" ..' "\n"
        r'tag.oscill(fx.dur, interval, Re(ranges)) .. "\\p1}m 0 100 b 40 100 35 0 50 0 b 65 0 60 100 100 100 "'
    )


def distill_layers(fields):
    source, result = fields[30], fields[28]
    if result == "shpx( )":
        lists = textwrap.dedent(source.split("\n", 1)[1].split("\tmaxloop(", 1)[0]).strip()
        fields[30] = (
            lists.replace("local ", "").replace(r"\\blur\\", r"\\blur0\\") +
            '\nassert(#styles == #shapes, "Cada figura necesita una lista de etiquetas.")'
        )
        fields[26] = "#shapes"
        fields[28] = '"{" .. styles[j] .. "}" .. shape.pick(shapes, j)'
    elif result == "triangle( )":
        parts = textwrap.dedent(source[source.index("\tlocal Shapes"):source.index("\treturn format")])
        fields[30] = (
            "Size = 35r;\n" + parts.replace("local ", "") +
            'assert(#Shapes == #bord and #Shapes == #c1 and #Shapes == #c3 and #Shapes == #a1,\n'
            '    "Cada capa necesita un dibujo, borde, colores y transparencia.")'
        )
        fields[26] = "#Shapes"
        fields[28] = r'format("{\\p1\\bord%s\\1c%s\\3c%s%s}%s", bord[j], c1[j], c3[j], a1[j], shape.pick(Shapes, j))'
    elif result == "atom( )":
        orbit = re.search(r'local S = (".+?")', source)[1]
        fields[30] = (
            f"orbit = {orbit};\n"
            'colors = color.palette{"&HFDC81B&", "&H0F8CFF&", "&H37FF39&"};\n'
            "angle = {0, 60, -240};\nspin = {2, 3, -2.31};\n"
            "tilt = {2.47, -2.31, 2.47};\nfinish = {3.47, -2.31, 3.47}"
        )
        fields[26] = "3"
        fields[28] = (
            r'format("{\\1c%s\\fr%s\\frx%s\\fry%s\\t(\\frx%s\\fry%s)}%s",' "\n"
            "    colors[j], angle[j], syl.start_time/spin[j], syl.start_time/tilt[j],\n"
            "    syl.end_time/spin[j], syl.end_time/finish[j], orbit)"
        )
    elif result == "stain( )":
        shapes = textwrap.dedent(source.split("\n", 1)[1].split("\tlocal size", 1)[0]).strip()
        fields[30] = (
            "minimum = 8;\nmaximum = 24;\nscale = 4;\n"
            'assert(minimum >= 1 and maximum >= 1 and scale > 0, "La cantidad de manchas y su escala deben ser positivas.");\n'
            "hue = var.line and var.line.hue or R(40, 300);\n"
            "saturation = var.line and var.line.saturation or R(40, 70);\n" +
            shapes.replace("local Shape =", "stains =") + ";\n"
            "size = j == 1 and Rr(10, 18) * scale or (R(12) == 1 and R(10, 15) or R(2, 5));\n"
            "tone = j == 1 and saturation or saturation / Rd(2, 4)"
        )
        fields[26] = "R(minimum, maximum)"
        fields[28] = (
            r'format("{\\pos(%s,%s)\\fscx%s\\fscy%s\\1c%s\\p1}%s",' "\n"
            "    syl.center + (j == 1 and 0 or Rs(syl.width/2)), syl.middle + (j == 1 and 0 or Rs(syl.height/2)),\n"
            "    var.loop.size, var.loop.size, color.random(hue, var.loop.tone, 100),\n"
            "    j == 1 and shape.pick(stains) or shape.circle)"
        )
    elif result == "thunder( )":
        fields[30] = (
            "amplitude = 18;\nthickness = 5;\n"
            "delay = R(math.max(0, l.dur - 10f))"
        )
        fields[28] = "shape.bolt(R(3, 6) + tag.only(R(16) == 1, R(8, 15)), amplitude, thickness)"
    elif result == "shape.filter( Shp, nil, mi_filter )":
        fields[30] = "spread = 20;\n" + source.split("mi_filter =", 1)[0].strip()
        fields[28] = "shape.jitter(Shp, math.min(maxj, 1024), spread, spread, 0)[1 + (j - 1) % 1024]"
    elif "clip_r( )" in fields[29]:
        fields[30] = "width = 9r"
        fields[29] = fields[29].replace("clip_r( )", r'tag.slice_clip(width) .. "\\bs0\\1cSC1"')
    elif "delay_filter" in fields[29]:
        fields[30] = "step = 1f"
        fields[29] = fields[29].replace("delay_filter", "tag.random_step(step, 2*step)")


def distill_amatsuki(fields):
    if fields[0] == "TLfx":
        fields[26] = "4"
        fields[30] = (
            "margin = 30r;\nheight = 0.9;\nshift = 2r;\nbeat = 10f;\n"
            'assert(beat > 0, "El intervalo de la marca debe ser positivo.");\n'
            'assert(margin >= 0 and height > 0, "Usa un margen desde cero y una altura positiva.");\n'
            "rect = shape.displace(shape.size(shape.rectangle, l.width/2 + margin, height*l.height), 0, shift);\n"
            "a = math.min(beat, (l.dur + 240)/4);\nb = 2.5*a;\nc = 3.5*a;\n"
            r'front = "\\fscx0\\t(b,c,\\fscx100)\\t(fx.dur-2*a,fx.dur-a,\\fscx0)";' "\n"
            r'back = "\\fscx0\\t(0,a,\\fscx100)\\t(b,c,\\fscx0)\\t(fx.dur-2*a,fx.dur-a,\\fscx100)\\t(fx.dur-a,fx.dur,\\fscx0)"'
        )
        fields[28] = (
            r'(j % 2 == 1 and "{\\an4" or "{\\an6") .. "\\pos(fx.pos_x,fx.pos_y)\\bs0" ..' "\n"
            r'((j == 1 or j == 4) and "\\1cSC1" or "\\1cSC3") .. (j % 2 == 1 and front or back) .. "\\p1}" .. rect ..' "\n"
            r'((j == 1 or j == 4) and "{\\1cSC3" or "{\\1cSC1") .. (j % 2 == 1 and back or front) .. "}" .. rect'
        )
        return
    fields[26] = "5"
    fields[30] = (
        "margin = 64r;\nheight = 0.9;\nshift = 2r;\nstroke = 4r;\n"
        'assert(margin >= 0 and height > 0 and stroke > 0, "Usa un margen desde cero, altura y grosor positivos.");\n'
        "w = l.width + margin;\nh = height*l.height + stroke;\n"
        'assert(w > stroke, "El grosor supera el ancho de la marca.");\n'
        "stride = math.min(1f, (l.dur + 240)/8);\nspan = math.min(l.width, l.dur + 240 - 4*stride);\n"
        "half = span/2;\na = half*h/(w+h);\nb = a + half"
    )
    tags = [
        r'"{\\an5\\pos(fx.pos_x,fx.pos_y+shift)\\bs0\\fscx(w)\\fscy(h)\\1a255\\t(half,span,1.7,\\1a100)\\fad(0,240)"',
        r'"{\\an8\\pos(fx.pos_x+(w-stroke)/2,fx.pos_y+shift-h/2+stroke)\\bs0\\fscx(stroke)\\fscy0\\1cSC3\\t(0,a,1.1,\\fscy(h-stroke))"',
        r'"{\\an6\\pos(fx.pos_x+w/2-stroke,fx.pos_y+shift+(h-stroke)/2)\\bs0\\fscx0\\fscy(stroke)\\1cSC3\\t(a,half,1.3,\\fscx(w-stroke))"',
        r'"{\\an2\\pos(fx.pos_x-(w-stroke)/2,fx.pos_y+shift+h/2-stroke)\\bs0\\fscx(stroke)\\fscy0\\1cSC3\\t(half,b,1.5,\\fscy(h-stroke))"',
        r'"{\\an4\\pos(fx.pos_x-w/2+stroke,fx.pos_y+shift-(h-stroke)/2)\\bs0\\fscx0\\fscy(stroke)\\1cSC3\\t(b,span,1.7,\\fscx(w-stroke))"',
    ]
    fields[12] = "l.end_time + 120 - (j - 1) * stride"
    fields[28] = "(" + choose("j", tags) + r') .. "\\p1}" .. shape.rectangle'


def distill_mark(fields):
    if fields[1].startswith("Amatsuki Mark"):
        distill_amatsuki(fields)
        return
    if fields[28].startswith("mark_SAO("):
        fields[30] = (
            "margin = 100;\nspacing = 24;\n"
            'assert(spacing > 0, "La separación entre marcas debe ser positiva.");\n'
            "width = spacing * ceil(math.round(l.width + margin) / spacing);\n"
            "count = math.max(0, ceil(l.width / spacing) - 1);\n"
            'base = format("m 0 0 l %s 0 m 0 16 l %s 16 ", width, width);\n'
            'tick = "m 9 7 l 0 16 l 16 16 l 25 7 l 9 7 ";\n'
            'beam = format("m 51 0 l 44 7 l 32 7 l 24 16 l 41 16 l 54 2 l %s 2 l %s 0 ", width, width);\n'
            'cap = "m 9 7 l 0 16 l 15 16 l 15 7 l 9 7 ";\n'
            'dash = "m 9 7 l 0 16 l 6 16 l 15 7 l 9 7 "'
        )
        fields[28] = (
            'j == 1 and base .. tick .. beam .. shape.displace(shape.array(tick, count, "array", spacing - 25), 2 * spacing, 7) or\n'
            "j == 2 and base .. shape.displace(cap, width - 15) .. shape.displace(shape.array(dash, 5, 0, -27), width - 75, 7) or\n"
            "line.text_stripped"
        )
    elif "mark_IS( )" in fields[28]:
        fields[30] = (
            "height = 1;\nwidth = 0.25;\n"
            'assert(height > 0 and width > 0, "Las dimensiones de las marcas deben ser positivas.");\n'
            "h = height * l.height;\nu = width * h;\nx1 = l.width + 7*u"
        )
        fields[28] = (
            "j == 1 and shape.polyline({\n"
            "    {u,0, 0,h/2, u,h, 2*u,h, u,h/2, 2*u,0},\n"
            "    {3*u,0, 2*u,h/2, 3*u,h, 4*u,h, 3*u,h/2, 4*u,0},\n"
            "    {5*u,0, 4*u,h/2, 5*u,h, x1,h, x1+u,h/2, x1,0},\n"
            "    {x1+u,0, x1+2*u,h/2, x1+u,h, x1+2*u,h, x1+3*u,h/2, x1+2*u,0},\n"
            "    {x1+3*u,0, x1+4*u,h/2, x1+3*u,h, x1+4*u,h, x1+5*u,h/2, x1+4*u,0}\n"
            "}) or line.text_stripped"
        )
    elif "mark_IS2( )" in fields[28]:
        fields[30] = (
            "width = 15;\ngap = 5;\n"
            'assert(width > 0 and gap >= 0, "Usa un ancho positivo y una separación de cero o más.");\n'
            "pad = width + gap;\nw = l.width + 4*pad;\nh = l.height - 3*l.descent + 2*pad;\n"
            "bottom = h - pad;\nx1 = w - pad;\nx2 = w - 2*pad"
        )
        fields[28] = (
            "j == 1 and shape.polyline({\n"
            "    {0,0, 0,h-width, width,h, w,h, w,bottom, w-width,bottom, w-width,pad, w,pad, w,width, w-width,0, 0,0},\n"
            "    {x1-width,bottom, x1-width,pad, x1,pad, x1,bottom},\n"
            "    {x2-width,bottom, x2-width,pad, x2,pad, x2,bottom}\n"
            "}, true) or line.text_stripped"
        )


def distill_frame(fields):
    right = "true" if fields[1].endswith(" RB") else "false"
    fields[11] = "l.start_time + (j <= 4 and (distance[j] - lead) * pace or -lead)"
    fields[22] = "j == 5 and 0 or 1"
    fields[26] = "7"
    fields[30] = (
        f"from_right = {right};\nmargin = 64r;\npadding = 5r;\nthickness = 4r;\nspeed = 0.28;\nlead = 200;\n"
        'assert(type(from_right) == "boolean", "Usa true o false en from_right.");\n'
        'assert(thickness > 0, "El grosor debe ser positivo.");\n'
        'assert(speed > 0, "La duración por píxel debe ser positiva.");\n'
        'assert(lead >= 0, "El anticipo debe ser cero o positivo.");\n'
        "w = l.width + margin;\nh = l.height + padding;\n"
        'assert(w > 0 and h > 0, "Revisa los márgenes. El marco debe tener ancho y altura positivos.");\n'
        "dx = w / 2;\ndy = h / 2;\nedge = from_right and dx or -dx;\n"
        "distance = {0, w, w+h, 2*w+h};\n"
        "pace = math.min(speed, l.dur / math.max(1, 4*(w+h) - lead), (l.dur + lead) / (7*w));\n"
        "wide = w * pace;\nhigh = h * pace;\ncycle = 2 * (w + h) * pace"
    )
    corners = ["x-dx,y-dy", "x+dx,y-dy", "x+dx,y+dy", "x-dx,y+dy"]
    paths = []
    for i, align in enumerate((7, 9, 3, 1)):
        duration, scale, size = (("high", "y", "h") if i % 2 else ("wide", "x", "w"))
        width, height = ("(thickness)", "0") if i % 2 else ("0", "(thickness)")
        paths.append(
            rf'"{{\\an{align}\\move({corners[i]},{corners[(i + 1) % 4]},cycle,cycle+{duration})'
            rf'\\bs0\\fscx{width}\\fscy{height}\\t(0,{duration},\\fsc{scale}({size}))'
            rf'\\t(cycle,cycle+{duration},\\fsc{scale}0)}}" .. shape.rectangle'
        )
    paths.extend([
        r'"{\\an(from_right and 3 or 1)\\move(x+edge,y+dy,x+edge,y-dy,fx.dur-wide,fx.dur)'
        r'\\1cSC3\\bs0\\fscx0\\fscy(h)\\t(0,2*wide,\\fscx(w))\\t(2*wide,4*wide,\\fscx0)}" .. shape.rectangle ..'
        r'"{\\fscx0\\t(2*wide,4*wide,\\fscx(w))\\t(5*wide,6*wide,\\fscy(thickness))\\1cSC4}" .. shape.rectangle',
        r'"{\\clip(x+edge,y-dy,x+edge,y+dy)\\bs0\\1c&H000000&\\t(0,2*wide,\\clip(x-dx,y-dy,x+dx,y+dy))'
        r'\\t(2*wide,4*wide,\\clip(x-dx,y-dy,x-dx,y+dy))}" .. line.text_stripped',
        r'"{\\clip(x+dx,y-dy,x+dx,y+dy)\\t(2*wide,4*wide,\\clip(x-dx,y-dy,x+dx,y+dy))'
        r'\\t(fx.dur-wide,fx.dur,\\clip(x-dx,y-dy,x+dx,y-dy))}" .. line.text_stripped',
    ])
    fields[28] = choose("j", paths)


def distill_title(fields):
    if fields[28] == "Mark_title( )":
        distill_frame(fields)
        return
    if fields[28] != "Title_Text( )":
        return
    x, y = re.search(r"local sx, sy = (.*?), (.+)", fields[30]).groups()
    right = "false" if "move_x.left" in x else "true"
    bottom = "true" if y.split(" or ")[0].endswith("bottom") else "false"
    flip_x = " * (-1)^(line.i - 1)" if "line.i" in x else ""
    flip_y = " * (-1)^(line.i - 1)" if "line.i" in y else ""
    fields[30] = (
        f"Dx = 150r;\npad = 30r;\nbar = 3.6r;\ndelay = 800;\nfrom_right = {right};\nfrom_bottom = {bottom};\n"
        'assert(type(from_right) == "boolean" and type(from_bottom) == "boolean", '
        '"Usa true o false en from_right y from_bottom.");\n'
        'assert(delay > 0, "La duración delay debe ser mayor que 0.");\n'
        'assert(bar > 0, "El grosor de la barra debe ser mayor que 0.");\n'
        f"sx = (from_right and 1 or -1){flip_x};\nsy = (from_bottom and 1 or -1){flip_y};\n"
        "fit = math.min(1, l.dur / (2 * delay + 1200));\nspan = delay * fit;\n"
        "fold = span + 200 * fit;\nbeat = 500 * fit;\n"
        "exit = math.min(500, span * 0.625);\n"
        "edge = sx * (l.width / 2 + pad);\norigin = edge + sx * Dx;\nbase = sy * l.height / 2;\n"
        'shade = color.interpolate(0.3, shape.color1, "&H000000&")'
    )
    fields[11] = "j <= 3 and l.start_time or l.end_time - span"
    fields[12] = "j <= 3 and l.end_time - span or l.end_time"
    fields[21] = "j == 1 and 5 + sx - 3 * sy or j == 5 and 5 - 3 * sy or 5"
    fields[26] = "5"
    fields[28] = "(j == 1 or j == 5) and shape.rectangle or line.text_stripped"
    fields[29] = "\n".join((
        r'j == 1 and "\\move(x+origin,y+base,x+edge,y+base,0,span)\\bs0\\fscx0\\fscy(l.height)\\1cSC1'
        r'\\t(0,span,0.9,\\fscx(l.width+2*pad))\\t(fold,fold+beat,0.8,\\fscy(bar)\\1c(shade))" or',
        r'j == 2 and "\\move(x-sx*Dx,y,x,y,0,span)\\bs0\\1c&H000000&\\clip(x+origin,fx.pos_t,x+origin,fx.pos_b)'
        r'\\t(0,span,0.92,\\clip(x+origin,fx.pos_t,x-edge,fx.pos_b))\\t(fold+beat,fold+2*beat,\\alpha255)" or',
        r'j == 3 and "\\clip(x+origin,y-base,x-edge,y-base)\\t(fold,fold+beat,0.8,\\clip(x+origin,y-base,x-edge,y+base))" or',
        r'j == 4 and "\\move(x,y,x,y+2*base,0,exit)\\clip(fx.pos_l-pad,fx.pos_t,fx.pos_r+pad,fx.pos_b)" or',
        r'"\\pos(x,y+base)\\bs0\\fscx(l.width+2*pad)\\fscy(bar)\\1c(shade)\\t(exit,span,\\fscx0)"',
    ))


def distill_edge_clip(fields):
    if fields[29] != "outclip( )":
        return
    both = fields[0] == "TLfx"
    prefix = fields[30].split("outclip =", 1)[0].rstrip()
    fields[30] = prefix + "\nmargin = 4r"
    fields[11] = "l.start_time + (delay2 - R(delay, 2 * delay))"
    fields[12] = "fx.start_time + l.dur" if both else "j < maxj and fx.start_time + delay or l.start_time + syl.start_time"
    fields[22] = "j < maxj and R(3) or 0" if both else "R(0, 3)"
    fields[26] = "4"
    mode = 'j < maxj and "flash" or "both"' if both else '"open"'
    fade = 120 if both else 0
    fields[29] = (f"tag.edge_clip({mode}, delay, margin),\n"
                  'j < maxj and "\\\\1c" .. color.pick(colors, j) or "",\n'
                  f'"\\\\fad(120,{fade})"')


def distill_fragments(fields):
    if fields[28] != "Animator_5( )":
        return
    both = fields[0] == "TLfx"
    unit = "char" if both else "syl"
    size = "12r" if both else "16r"
    w, h = ("side / 2", "side / 3") if both else ("side * 3 / 8", "side * 3 / 8")
    fields[30] = f"delay = 10f;\nslices = 4;\nscatter = 0.25;\nside = {size};\nreplay(2)"
    fields[26] = "J == 2 and R(2, 4) or slices"
    fragment = f"shape.size(shape.rectangle, R({w}, side), R({h}, side))"
    if both:
        duration = "l.dur"
        lead = fields[11].removeprefix("l.start_time")
        tail = fields[12].removeprefix("l.end_time")
        if lead != tail:
            fields[30] += f";\nlead = {lead.removeprefix(' + ')};\ntail = {tail.removeprefix(' + ')}"
            fields[11:13] = ["l.start_time + lead", "l.end_time + tail"]
            duration = "(l.dur + tail - lead)"
        fields[30] += f";\nspan = math.min(delay, {duration} / 2)"
        motion = ('shape.lmove({fx.pos_x + Rsr(12), fx.pos_y, fx.pos_x, fx.pos_y,\n'
                  'fx.pos_x + Rsr(12), fx.pos_y}, time_edges(delay)) .. tag.clip() .. "\\\\134c~\\\\134a~"')
        scale = r"\\fscxy100\\t(span / 2,span,\\fscxy0)\\te(span / 2,span,\\fscxy100)"
    elif fields[0] == "LIfx":
        motion = r'"\\move(fx.pos_x + Rsr(12),fx.pos_y,fx.pos_x,fx.pos_y,0,delay)" .. tag.clip()'
        scale = r"\\blur0.6\\fscxy100\\t(0.7 * delay,delay,\\fscxy0)"
    else:
        motion = r'"\\move(fx.pos_x,fx.pos_y,fx.pos_x + Rsr(12),fx.pos_y,fx.dur - delay,fx.dur)" .. tag.clip()'
        scale = r"\\blur0.6\\fscxy0\\te(0.7 * delay,delay,\\fscxy100)"
    position = f"\\\\pos(fx.pos_x + Rs(2 * scatter * {unit}.width),fx.pos_y + Rs(scatter * {unit}.height))"
    if both:
        fields[28] = f'J == 1 and "{{" .. {motion} .. "}}" .. char.text or\n{fragment}'
        fields[29] += f',\ntag.only(J == 2, "{position}\\\\bs0{scale}")'
    else:
        fields[28] = f"J == 1 and syl.text or\n{fragment}"
        fields[29] += f',\nJ == 1 and {motion} or\n"{position}\\\\bs0{scale}"'


def distill_animator(fields):
    delay = fields[30].split("local delay = ", 1)[1].splitlines()[0]
    fields[11:13] = [f"l.start_time + ({delay})", "fx.start_time + l.dur"]
    fields[26] = "2, 2"
    move = re.search(r"shape\.lmove\( (\{[^\n{}]+\}),", fields[30])[1]
    first, last = re.findall(r"tag\.clip\( .+?, char\.height \)", fields[30])
    body = fields[30].split('return format( "%s%s', 1)[1].split('"', 1)[0]
    body = body.replace("%s", f'" .. {last} .. "')
    fields[29] = f'shape.lmove({move}, time_edges(8f)),\n{first},\n"{body}"'
    fields[30] = ""


def distill_shine(fields):
    if fields[30].startswith("delay ="):
        fields[30] = "delay = 600;\nspan = 400;\nreplay(2)"
        fields[11] = ("J == 1 and l.start_time + delay * (j - 1) / maxj or\n"
                      "l.end_time + (delay * ((j - 1) / maxj - 1) - span)")
    else:
        fields[30] = "span = 600;\nreplay(2)"
        fields[11] = ("J == 1 and l.start_time + (time_li(40) + R(100)) or\n"
                      "l.end_time + (time_lo(40) + R(100))")
    fields[12] = "fx.start_time + span"
    fields[29] = fields[29].removeprefix("Shine( ), ")


def distill_slider(fields):
    prefix, body = fields[30].split("slider = function", 1)
    if "syl.height" in body:
        fields[30] = prefix + (
            "size = syl.width + 4 * Dxy;\n"
            'profile = "m 0 0 l %s 0 m 0 %s l %s %s m 0 %s l 0 %s l %s %s l %s %s"'
        )
        path = ("format(profile, size, syl.height, size, syl.height, syl.height * (j - 1) / maxj, "
                "syl.height * j / maxj, size, syl.height * j / maxj, size, syl.height * (j - 1) / maxj)")
    else:
        fields[30] = prefix + (
            "size = floor(syl.width + 4 * Dxy);\n"
            'path = format("m 0 %d l %d %d l %d 0 l 0 0 m 0 %d l %d %d", size / 2, size, size / 2, size, size, size, size)'
        )
        path = "path"
    fields[29] = re.sub(
        r"slider\( syl.width \+ 4 \* Dxy, (theta(?: \+ 180 \* \(j - 1\))?) \)",
        rf"shape.displace(shape.rotate({path}, \1), syl.center, syl.middle, 'center')", fields[29]
    )


def distill_motion(fields):
    if fields[29] == "SNSD( )":
        distill_rotation(fields)
    elif fields[29] == "Animator_1( )":
        distill_animator(fields)
    elif fields[29].startswith("Shine( ), "):
        distill_shine(fields)
    elif "slider = function" in fields[30]:
        distill_slider(fields)
    key = fields[29]
    if key not in ("move_char( )", "Stela_move( )", "clip_multi( )", "madness( )"):
        return
    setup, body = fields[30].split(key.split("(")[0] + " = function", 1)
    setup = setup.replace("1.00 * l.height", "l.height")
    first, last = re.findall(r"return (.+)", body)
    offset = re.search(r'retime\( "preline", ([^,]+),', body)[1].strip()
    offset = offset.replace("-30li", "time_li(-30)")
    fields[26] = re.search(r"maxloop\( (.+) \)", body)[1]
    fields[12] = "fx.start_time + l.dur / 2"
    if key == "move_char( )":
        tail = 400 if "l.center" in first else 200
        fields[11] = "l.start_time + offset + (j - 1) * l.dur / 2"
        fields[12] += f" + (j - 1) * {tail}"
        fields[29] = f"j == 1 and {first} or\n{last}"
        fields[30] = setup + f"offset = {offset}"
        return
    if key == "madness( )":
        offset = "delay2 - (J == 1 and remember(j, R(delay) + delay / 2) or recall[j])"
        a, b = re.findall(r'return format\( "([^"]+)"', body)
        move_in, intro = a.split("%s")
        move_out, outro = b.split("%s")
        clip, other = re.findall(r"tag\.clip\( .+ \)", body)
        if clip != other:
            raise ValueError(f"{fields[1]} usa dos recortes distintos")
        fields[29] = (f'J == 1 and "{move_in}" or "{move_out}",\n{clip},\n'
                      f'J == 1 and "{intro}" or "{outro}"')
    elif key == "clip_multi( )":
        setup += "delay = 460;\n"
        first, clip = first.replace("460", "delay").split(" .. ")
        last, other = last.replace("460", "delay").split(" .. ")
        if clip != other:
            raise ValueError(f"{fields[1]} usa dos recortes distintos")
        fields[29] = f"J == 1 and {first} or\n{last},\n{clip}"
    else:
        fields[29] = f"J == 1 and {first} or\n{last}"
    fields[11] = f"l.start_time + {offset} + (J - 1) * l.dur / 2"
    fields[30] = setup + "replay(2)"


def distill_noise(fields):
    if "text_shapes = function( Ratio, Pixel )" not in fields[30]:
        return
    prefix, body = fields[30].split("text_shapes = function( Ratio, Pixel )", 1)
    suffix = re.split(r"return\s+text_filter\s+end", body, maxsplit=1)[1]
    count = re.search(r"local n = ([^\n]+)", body)[1]
    scale = "1" if "text_shapes( 1 )" in fields[28] else re.search(r"local Ratio = Ratio or ([\d.]+)", body)[1]
    settings = f"{prefix}scale = {scale};\npixel = 3{suffix}"
    if count == "maxj - 1":
        test, index = ("j < maxj", "j") if "j < maxj" in fields[28] else ("j > 1", "j - 1")
        fields[28] = f"{test} and shape.noise_frame(text_shp, maxj - 1, scale, pixel, {index}) or syl.text"
    elif fields[26] == "#text_shapes( )":
        settings += (f";\ncount = {count};\nlast = 1 + (scale - 1) / math.max(count, 1);\n"
                     "shapes = shape.noise(text_shp, count, scale, last, pixel, pixel)")
        fields[26] = "#shapes"
        fields[28] = "shapes[j]"
    else:
        last = ", 1" if "Ratio - (Ratio - 1)" in body else ""
        settings += f";\ncount = {count}"
        fields[28] = f"shape.noise_frame(text_shp, count, scale, pixel, j{last})"
    fields[30] = settings


def fit_translation(fields):
    start = fields[11].removeprefix("l.start_time + ")
    stop = fields[12].removeprefix("l.end_time + ")
    if fields[11:13] == ["l.start_time - 100", "l.end_time - 100"]:
        fields[11], fields[12] = "math.max(0, l.start_time - 100)", "fx.start_time + l.dur"
        return
    if start == fields[11]:
        return
    if (start == stop and ("mid" in start or "li " in start)) or (
        "li - " in start and start.endswith("+ 200") and stop == start.replace("li - ", "lo + ").replace("+ 200", "- 200")
    ):
        fields[11] = f"math.max(0, l.start_time + {start})"
        fields[12] = "fx.start_time + l.dur"
    elif start == "30mid1 - 540" and stop == "30mid1 - 140":
        fields[11] = "math.max(0, l.start_time + 30mid1 - 540)"
        fields[12] = "fx.start_time + l.dur + 400"
    elif start == "30mid1 - 340 - R( 0, 4 ) * 1f":
        fields[11] = "math.max(0, l.start_time + 30mid1 - 340) - R(0, 4) * 1f"
        fields[12] = "math.max(0, l.start_time + 30mid1 - 340) + l.dur + R(0, 4) * 1f"
    elif fields[12] == "fx.start_time + l.dur" or start == "20mid1 + (j - 1) * 2f":
        fields[11] = f"math.max(0, l.start_time + {start})"
    else:
        if start.startswith("(") and start.endswith(")"):
            start = start[1:-1]
        half = re.fullmatch(r"(.+) \+ \(([jJ]) - 1\) \* (?:l\.dur / 2|0\.5 \* l\.dur)", start)
        if not half:
            return
        if fields[12].startswith("l.start_time + ("):
            fields[12] = "fx.start_time + l.dur / 2" + (" + (J - 1) * 400" if "l.dur + 400" in fields[12] else "")
        if fields[12].startswith("fx.start_time + l.dur / 2"):
            fields[11] = f"math.max(0, l.start_time + {half[1]}) + ({half[2]} - 1) * l.dur / 2"


def fit_duration(fields):
    if fields[11] == "l.start_time + 40li - 20 * char.n + 300":
        fields[30] = (
            "stagger = 40;\npadding = 100;\n"
            'assert(stagger >= 0 and padding >= 0, "Usa valores de separación y margen iguales a cero o positivos.");\n'
            "stride = math.min(stagger, l.dur / math.max(1, char.n));\n"
            "shift = math.max(-l.start_time, stride * (char.i - 1 - char.n / 2));\n"
            "inset = math.min(padding, math.max(0, l.dur - 1f) / 2);\n" + fields[30]
        ).rstrip()
        fields[11], fields[12] = "l.start_time + shift + inset", "l.end_time + shift - inset"
    elif fields[11] == "l.start_time + 30li - 15 * char.n + 200" and "30li" in fields[12]:
        fields[30] = (
            "shift = math.max(-l.start_time, time_li(30) - 15 * char.n + 200);\n"
            "inset = math.min(400 - 30 * char.n, math.max(0, l.dur - 1f))"
        )
        fields[11], fields[12] = "l.start_time + shift", "l.end_time + shift - inset"
    elif fields[1] == "No Game No Life OP 1 Line":
        fields[12] = "l.end_time - math.min(300, l.dur / 2)"
    elif fields[1] == "Bakura II TL":
        fields[11], fields[12] = "l.start_time + inset", "l.end_time - inset"
        fields[30] = "inset = math.min(200, l.dur / 3);\n" + fields[30]
    if fields[1] in ("Before Line I Hexagon", "Before Line II Circle"):
        fields[30] = fields[30].replace("Space =", 'assert(Size > 0, "El tamaño de la figura debe ser positivo.");\nSpace =')
    start, stop = fields[11:13]
    if fields[1] in ("Disolve Clip I", "Disolve Clip II"):
        fields[30] += '\nassert(delay1 >= 0, "La extensión delay1 debe ser de 0 ms o más.")'
        fields[29] = fields[29].replace("600m", "math.min(600m, fx.dur)")
    elif fields[1] == "Sakura Flower I HL":
        fields[30] += '\nassert(delay >= 0, "La duración del movimiento debe ser de 0 ms o más.")'
    elif stop in ("fx.start_time + span", "fx.start_time + delay") or start == stop + " - delay" or stop == start + " + delay":
        key = "span" if stop == "fx.start_time + span" else "delay"
        fields[30] += (f'\nassert({key} >= 1, "La duración {key} debe ser de al menos 1 ms. '
                       'Usa 10 ms o más para que se conserve al guardar en ASS.")')
    elif stop.startswith(("fx.start_time + var.syl.delay + R", "fx.start_time + delay + R")):
        fields[30] += '\nassert(delay >= 0, "El valor de delay debe ser cero o positivo.")'


def distill_choices(fields):
    if "mi_shape = shape.displace( shape.ratio( mi_shape," in fields[30]:
        fields[30] = fields[30].replace("mi_shape =", "path =", 1).replace("shape.ratio( mi_shape,", "shape.ratio( path,")
    if "shp = shape.rectangle;" in fields[30] and "shape.size( shp, Size )" in fields[30]:
        fields[30] = fields[30].replace("shp = shape.rectangle;\n", "").replace("shape.size( shp, Size )", "shape.size(shape.rectangle, Size)")
    elif "shape.size( shp, Size )" in fields[30]:
        fields[30] = fields[30].replace("shp =", "path =", 1).replace("shape.size( shp, Size )", "shape.size(path, Size)")
    if fields[28].startswith("(j == 1) and mi_shape or "):
        fields[28] = "tag.only(j == 1, mi_shape, " + fields[28].split(" or ")[1] + ")"
    if "and var.loop.Dx or 0" in fields[23]:
        fields[23] = fields[23].replace("((char.i % 2 == 0) and var.loop.Dx or 0)", "(1 - char.i % 2) * var.loop.Dx")
        fields[24] = fields[24].replace("((char.i % 2 == 1) and var.loop.Dy or 0)", "(char.i % 2) * var.loop.Dy")
    if "table.ipol( { color1, color2 }" in fields[29]:
        fields[30] += "\ncolors = table.strings({color1, color2}, 2)"
        fields[29] = fields[29].replace("table.ipol( { color1, color2 }, maxj )", "table.ipol(colors, maxj)")
    if "var.loop.delay )" in fields[12]:
        fields[12] = fields[12].replace("tag.only( j == maxj, 0, var.loop.delay )", "(j == maxj and 0 or var.loop.delay)")
    choices = {
        "Shine = R( 7 )": ("Shine", "number", "El valor de Shine debe ser un número."),
        "D = R( 65 )": ("D", "number", "El valor de D debe ser un número."),
        "Circle = R( 3 )": ("Circle", "boolean", "Usa true o false en Circle."),
        "{angle=Ang}": ("Ang", "number", "El ángulo Ang debe ser un número en grados."),
        "tone = j == 1": ("tone", "number", "La saturación tone debe ser un número."),
    }
    for marker, (key, kind, message) in choices.items():
        if marker in fields[30]:
            fields[30] += f'\nassert(type({key}) == "{kind}", "{message}")'
    if "var.loop.my_shape" in fields[28]:
        fields[30] += '\nassert(type(my_shape) == "string", "Escribe un dibujo ASS en my_shape.")'
    if "var.loop.Size" in fields[28]:
        fields[30] += '\nassert(Size > 0, "El tamaño Size debe ser positivo.")'


def correct(fields):
    name = fields[1]
    source = VARIABLE_TOKEN.sub(lambda match: match[1] or "", fields[30])
    fields[30] = "\n".join(line.rstrip() for line in source.splitlines()
                           if line.strip() and not re.match(r"^[Hh]int\s*=", line))
    fields[29] = fields[29].replace(r"\\1a( tag.ipol( 1m, alpha1, alpha2 ) )", r"\\1a-{ alpha1, alpha2 }")
    if name.startswith("Text Animator 01 "):
        fields[29] = fields[29].replace("fx.pod_t", "fx.pos_t")
    if name == "Spark Shine III Left Right":
        fields[29] = fields[29].replace("org(fx.pos_x, fx.pos_x -", "org(fx.pos_x, fx.pos_y -")
    if name.startswith("Anata Wa Dare Desuka"):
        fields[29] = fields[29].replace("clipx( )", "clipx(delay)")
        fields[30] = fields[30].replace("dealy2", "delay2").replace("\tlocal delay = delay or 240\n", "")
    if name.startswith("Char Under Sea"):
        for i in (11, 12):
            fields[i] = re.sub(r"30(li|lo|mid1|mid2)", r"time_\1(delay)", fields[i])
            fields[i] = fields[i].replace("15 * char.n", "delay * char.n / 2")
        fields[30] = fields[30].replace("delay = 12;", "delay = 30;")
    if name.startswith("Evermore III"):
        fields[30] = fields[30].replace("Dxy = 0.55 * l.height;\n", "")
        if "delay" not in fields[11] + fields[12]:
            fields[30] = fields[30].replace("delay = 6f;", "delay = 1.35f;")
            fields[29] = fields[29].replace("1.35f", "delay")
    if name.startswith("Equalizer Sound ") and "sound" in fields[29]:
        axis = "x" if "Horizontal" in name else "y"
        fields[30] = (
            "delay = 300;\nminimum = 40;\nmaximum = 120;\nhues = {180, 360};\n"
            "colors = {color.random(hues), color.random(hues)}"
        )
        fields[29] = fields[29].split(", sound", 1)[0] + f", tag.equalizer('{axis}', minimum, maximum)"
    if name == "Love Lap OP 1 HL Hearts":
        fields[30] = "color1 = color.random(360, 50);\ncolor2 = color.random(360, 50)"
    if name == "Math Bezier III HL":
        fields[30] = fields[30].replace("color.random( { 180, 540 } )", "color.random(180)")
    if name.startswith("Senoidal Move I "):
        fields[30] = "Dx = 26r;\nangle = 0.025;\nwaves = 3.5"
        fields[29] = fields[29].replace("Ang( 3.5, 0.025 )", "tag.oscill_fr(angle, waves)")
    if name.startswith("Chess Multi Color"):
        fields[29] = fields[29].replace("char.height, 71", "char.height, 79")
    if name.startswith("Shine Twist "):
        fields[29] = fields[29].replace(r"\\3c&HFFFFFF&\\blur4)", r"\\3c&HFFFFFF&\\blur4)(0, fx.dur - 2f)")
    if name.startswith(("Sparkling I ", "Big Pixel I ")) and "var.loop.Dy" in fields[24]:
        fields[30] = (
            "lag = 1;\namplitude = 0.2;\n"
            "phase = math.max(0, j - 1 - lag) / math.max(1, maxj - 1);\n"
            "Dy = amplitude * l.height * (2 * sin(pi * phase) - 1) + Rrs(5)"
        )
    if name == "Damation VII Hexagons midline":
        fields[30] = fields[30].replace('fx.pos_y ), "center" )', 'fx.pos_y, "center" ) )')
    distill_fragments(fields)
    distill_edge_clip(fields)
    distill_title(fields)
    if fields[26] == "(line.dur - 600) / 920":
        fields[26] = "math.max(0, (line.dur - 600) / 920)"
    if fields[25] == "fx.dur - delay, fx.delay":
        fields[25] = "fx.dur - delay, fx.dur"
    if fields[18] == "char.niddle":
        fields[18] = "char.middle"
    if fields[28] == "akanesasu( )":
        fields[28] = 'akanesasu() or ""'
    if fields[11] == fields[12]:
        if name.startswith("Template pre"):
            fields[11] += " - 4f"
        elif name.startswith("Template post"):
            fields[12] += " + 4f"
    if name == "Akanesasu Shoujo OP 1":
        fields[30] = fields[30].replace(r"\\4shad", r"\\yshad")
    if name.startswith("In Mark Syl"):
        fields[29] = re.sub(r'(400,600,\\\\1?3a255)"', r'\1)"', fields[29])
    elif name == "Evermore II V Line" and "delay" in fields[11] + fields[12]:
        fields[30] = "delay = 6f;\n" + fields[30]
    elif name == "Spark Shine VI Horizontal":
        fields[29] = fields[29].replace(r"1.2\\t(2f,", r"1.2)\\t(2f,")
    elif name == "Genki Desuka HL":
        fields[29] = fields[29].replace('var.line.color2 )" )', 'var.line.color2 ) )" )')
    elif name.startswith("Mark Line "):
        fields[30] = "gap = math.max(0, l.posttime);\nnext_line = linefx[ii + 1] or l"
        fields[12] = "l.end_time + gap"
        fields[29] = fields[29].replace("linefx[ ii + 1 ].", "next_line.").replace("l.posttime", "gap")
    elif name == "function shape lmove":
        fields[30] = ("delay = 200;\nheight = 150;\n"
                      'assert(delay > 0, "El intervalo debe ser positivo.");\n'
                      "travel = math.min(delay, l.dur / 2)")
        fields[29] = ("shape.lmove({-l.width/2, fx.pos_y, fx.pos_x, fx.pos_y - height,\n"
                      "    fx.pos_x, fx.pos_y, xres + l.width/2, fx.pos_y}, nil, {0, fx.dur - travel})")
    elif name == "Tenka Muteki I Despixel Syl":
        fields[12] = "fx.start_time + 920"
    if r"\\t(2f,%s,\\fscxyr1)" in fields[29] and "format" not in fields[29]:
        fields[29] = fields[29].replace("2f,%s,", "2f,fx.dur,")
    if r"\\42faxy" in fields[29]:
        fields[29] = fields[29].replace(r"\\42faxy", r"\\faxy")
    if name.startswith(("つき", "Solar")):
        fields[23] = fields[23].replace("syl[ syl.i + 1 ].center", "syl[ math.min(syl.n, syl.i + 1) ].center")
    if "var.line.Ang[ syl.i ] ) )" in fields[29]:
        fields[30] = fields[30].replace("syl[ syl.i + 1].center", "syl[ math.min(syl.n, syl.i + 1) ].center")
        fields[29] = fields[29].replace("var.line.Ang[ syl.i ] ) )", "var.line.Ang[ syl.i ] )")
    if "px( var.loop.Angle )d50r" in fields[23]:
        fields[23] = fields[23].replace("px( var.loop.Angle )d50r", 'math.polar( var.loop.Angle, 50r, "x" )')
        fields[24] = fields[24].replace("py( var.loop.Angle )d50r", 'math.polar( var.loop.Angle, 50r, "y" )')
    if name == "raura soyu I Line":
        fields[30] = fields[30].replace(
            "maxloop( ceil( w/40 ) )",
            "if w <= 0 then w = math.max(1, syl.width) end\n\tmaxloop(ceil(w/40))")
    if name == "Energy Power I Line":
        fields[30] = 'height = 0.2;\nassert(height > 0, "La altura de la barra debe ser positiva.")'
        fields[27] = "0, height * l.height"
        fields[29] = r'j == 1 and "\\bord1r\\shad0\\1a255\\fscx(l.width)" or "\\bs0" .. tag.syllable_progress()'
    if name == "Crazy Move IV":
        fields[29] = fields[29].replace("fscxyroRc(", "fscxyirRc(")
    if name == "In Mark Syl IV Bubble 2":
        fields[29] = fields[29].replace(r"\\blu4\\", r"\\blur4\\")
    if name.startswith("Ghost Shake Syl"):
        fields[30] = fields[30].replace("color1 = color.color1", "color1 = text.color1")
    if name in ("Bezier Snake I HL", "Bezier Snake I TL I", "Bezier Snake I TL II"):
        fields[30] = fields[30].replace(".center + l.left or 60r", ".center or 60r")
    if name == "Circle Zoom HL":
        fields[30] = fields[30].replace("line.left + line.kara", "line.kara")
    if name == "Monenote V Center":
        fields[30] = fields[30].replace(r'.. "\\iclip(', r'.. shape.style .. "\\iclip(')
    distance = "line.kara[ syl.i ].center - line.kara[ syl.i - 1 ].center"
    if "loops = (syl.i == 1)" in fields[30]:
        fields[30] = fields[30].replace(distance, f"abs({distance})")
    if name.startswith("Asault"):
        distill_asault(fields)
    if name.startswith("Jump Dancing frz ") and ".dur / 3" in fields[29]:
        fields[26] = "syl.dur > 0 and 1 or 0"
    if name == "Jitter ShadOscill Darkara I":
        fields[30] = "dark_ciclo = 100;\ndark_loop = syl.dur / dark_ciclo;\n" + fields[30].split("\n", 2)[2]
    if name.startswith("Clip Grip Multi III Distort"):
        fields[30] = fields[30].removeprefix("oscill_default = true;\n")
    distill_quadrants(fields)
    distill_aruki(fields)
    distill_random_text(fields)
    distill_animated_clip(fields)
    distill_ghost(fields)
    distill_halves(fields)
    distill_sweeps(fields)
    if fields[28] == 'akanesasu() or ""':
        distill_akanesasu(fields)
    if fields[28].startswith("var.loop.frecuencia("):
        distill_bands(fields)
    distill_mark(fields)
    distill_layers(fields)
    distill_center(fields)
    if fields[28].startswith(("Mask(", "Mask2(", "Mask3(")):
        distill_masks(fields)
    if name == "Dimension W OP 1 Flashing":
        distill_flashing(fields)
    if name == "Shigatsu Op 1":
        distill_shigatsu(fields)
    distill_track(fields)
    distill_lightning(fields)
    distill_motion(fields)
    distill_jumps(fields)
    distill_jump_clip(fields)
    distill_split_clip(fields)
    distill_zigzag(fields)
    distill_timing(fields)
    distill_noise(fields)
    if name == "Morphism Syl VI":
        fields[30] = "Px = 4r;\ntbl = shape.jitter(text.to_shape(), 4, Px, Px, 5)"
    if name.startswith("Animated Syl Static Niose") and "txt_table" in fields[30]:
        body = fields[30]
        angle = "0"
        if "local Angle" in body:
            x = y = "5r" if "5r" in body else "6r"
            angle = "syl.i % 2 == 1 and 45 or 135" if "syl.i" in body else "135" if "135" in body else "45"
        elif "Dyx" in body:
            x, y = "syl.i % 2 == 1 and 5r or 0", "syl.i % 2 == 0 and 5r or 0"
        else:
            x, y = ("5r", "0") if "Dx" in body else ("0", "5r")
        fields[30] = (f"Dx = {x}; Dy = {y};\n"
                      f"txt_table = shape.noise(text.to_shape(), 3, 1, 1, Dx, Dy, 2, Dx, Dy, {angle})")
    match = re.fullmatch(r"text\.to_pixels\(\s*syl\.text,\s*(\d),\s*([\w.]+),\s*(\d+)\s*\)", fields[28])
    if match:
        fields[28] = f"text.particles(syl.text, {match[1]}, {match[2]}, sample)"
        fields[30] = f"sample = {match[3]};\n{fields[30]}".rstrip()
        fields[29] = fields[29].replace(r'tag.glitter( ), "\\shad0\\fad', r'tag.glitter(), "\\fad')
    if "Angx( )" in fields[29] and "local Gyrex" in fields[30]:
        prefix, body = fields[30].split("Angx = function( )", 1)
        cycle = body.split("local osc = ", 1)[1].splitlines()[0]
        fields[30] = prefix + "osc = " + cycle + body.split("\nend", 1)[1]
        fields[29] = fields[29].replace("Angx( )", "tag.oscill_fr(Ang, osc)")
    if "syl.widtht" in fields[29] and "tag.clip(" in fields[29]:
        fields[29] = fields[29].replace("fx.pos_l", "(fx.pos_l - syl.prespacewidth)")
    if name in {"Hamatora Re Triangle HL", "Motor Gear HL"}:
        fields[17] += " - syl.prespacewidth"
    if name in {"Quadrilateral VI HL 3D", "Star HNsW ED 4 HL"}:
        distill_crossing(fields)
    distill_curve(fields)
    distill_shapes(fields)
    if name.startswith("Morphism Syl "):
        fields[30] = fields[30].replace("syl.dur / 2f", "math.max(1, syl.dur / 2f)")
    if fields[0] == "TLfx":
        fit_translation(fields)
    fit_duration(fields)
    distill_lists(fields)
    distill_choices(fields)
    return fields


def originals():
    onset = "l.start_time + syl.start_time"
    end = "l.start_time + syl.end_time"
    enter = "l.start_time - 300 + 110 * (syl.i - 1) / math.max(1, syl.n - 1)"
    leave = "l.end_time + 140 + 110 * (syl.i - 1) / math.max(1, syl.n - 1)"
    timing = {"LIfx": (enter, onset), "HLfx": (onset, end), "LOfx": (end, leave),
              "SHfx": (onset, end), "TLfx": ("l.start_time", "l.end_time"),
              "FTfx": ("l.start_time", "l.end_time")}
    layers = {"LIfx": 0, "HLfx": 2, "LOfx": 0, "SHfx": 1, "TLfx": 0, "FTfx": 0}

    def recipe(mode, tags, *, x="fx.pos_x", y="fx.pos_y", motion="", loops="1", size="", result=None, **parameters):
        variables = ";\n".join(f"{key} = {value}" for key, value in parameters.items())
        unit = "line" if mode in ("TLfx", "FTfx") else "syl"
        template = {"TLfx": "Translation Line", "FTfx": "Line"}.get(mode, "Syl")
        if mode != "SHfx":
            tags = r"\shad0\3cSC3" + tags
        return [mode, "Keres · " + name, template, "1", "0", accent, edge, "#141125",
                "0", "0", "0", *timing[mode], "", "", "", "", unit + ".center", unit + ".middle",
                "", "", "5", f"l.layer + {layers[mode]}", x, y, motion, loops, size,
                result or ("syl.text" if unit == "syl" else "line.text_stripped"),
                json.dumps(tags), variables, "Lua", "0", "0", ""]

    name, accent, edge = "Aurora", "#73F6DD", "#182441"
    yield recipe("LIfx", r"\bord(borde)\blur(brillo)\fad(entrada,0)\t(0,tiempo,\blur(desenfoque))",
                 y="fx.pos_y + altura, fx.pos_y", motion="0, tiempo",
                 borde="1.6r", brillo="3r", desenfoque="0.4r", altura="8r", entrada=140, tiempo=180)
    yield recipe("HLfx", r"\bord(borde)\1cSC1\fscxyr(escala)\t(0,fx.dur,\fscxyr1)",
                 borde="1.8r", escala=1.1)
    yield recipe("LOfx", r"\bord(borde)\blur(desenfoque)\1cSC1\t(0,tiempo,\1cTC1)\fad(0,salida)",
                 borde="1.6r", desenfoque="0.4r", tiempo=140, salida=135)
    yield recipe("SHfx", r"\bord0\shad0\blur(desenfoque)\fad(entrada,salida)\t(0,fx.dur,\frz(giro))",
                 x="syl.left, syl.right", y="syl.bottom + margen", size="tamano", result="shape.diamond",
                 tamano="5r", margen="2r", giro=120, desenfoque="0.8r", entrada=24, salida=95)
    yield recipe("TLfx", r"\bord(borde)\blur(desenfoque)\fad(entrada,salida)",
                 y="fx.pos_y + altura, fx.pos_y", motion="0, tiempo",
                 borde="1.6r", desenfoque="0.5r", altura="6r", tiempo=160, entrada=170, salida=170)

    name, accent, edge = "Pulso", "#FFC75A", "#341A39"
    yield recipe("LIfx", r"\bord(borde)\fscxyr(escala)\fad(entrada,0)\t(0,tiempo,\fscxyr1)",
                 borde="1.8r", escala=0.85, entrada=100, tiempo=155)
    yield recipe("HLfx", r"\bord(borde)\1cSC1\t(0,fx.dur * 0.28,\fscxyr(escala))"
                 r"\t(fx.dur * 0.28,fx.dur,\fscxyr1)", borde="2r", escala=1.16)
    yield recipe("LOfx", r"\bord(borde)\1cSC1\t(0,tiempo,\1cTC1)\fad(0,salida)",
                 borde="1.8r", tiempo=105, salida=110)
    yield recipe("SHfx", r"\bord0\shad0\blur(desenfoque)\fad(entrada,salida)",
                 x="fx.pos_x, fx.pos_x + (j - 2) * distancia",
                 y="syl.top, j == 2 and syl.top - altura or syl.top - lateral",
                 size="tamano", loops="3", result="shape.circle",
                 tamano="3.2r", distancia="13r", altura="14r", lateral="8r",
                 desenfoque="0.45r", entrada=15, salida=100)
    yield recipe("TLfx", r"\bord(borde)\1cSC1\fad(entrada,salida)", borde="1.8r", entrada=110, salida=145)

    name, accent, edge = "Tinta", "#FF98BD", "#261C36"
    yield recipe("LIfx", r"\bord(borde)\fad(entrada,0)\blur(brillo)\t(0,tiempo,\blur(desenfoque))",
                 x="fx.pos_x - distancia, fx.pos_x", motion="0, tiempo",
                 borde="1.5r", brillo="1.5r", desenfoque="0.3r", distancia="8r", tiempo=185, entrada=135)
    yield recipe("HLfx", r"\bord(borde)\1cSC1\blur(desenfoque)\t(0,fx.dur,\1cTC1)",
                 borde="1.5r", desenfoque="0.3r")
    yield recipe("LOfx", r"\bord(borde)\blur(desenfoque)\fad(0,salida)",
                 x="fx.pos_x, fx.pos_x + distancia", motion="fx.dur - salida, fx.dur",
                 borde="1.5r", desenfoque="0.3r", distancia="7r", salida=140)
    yield recipe("SHfx", r"\bord0\shad0\blur(desenfoque)\fad(entrada,salida)",
                 y="syl.bottom + margen", size="syl.width, grosor", result='"m 0 0 l 100 0 100 100 0 100"',
                 grosor="2.2r", margen="2r", desenfoque="0.6r", entrada=30, salida=85)
    yield recipe("TLfx", r"\bord(borde)\blur(desenfoque)\fad(entrada,salida)",
                 x="fx.pos_x + distancia, fx.pos_x", motion="0, entrada",
                 borde="1.5r", desenfoque="0.3r", distancia="7r", entrada=140, salida=140)

    name, accent, edge = "Lectura", "#EDEAFB", "#19102F"
    yield recipe("FTfx", r"\bord(borde)\1cSC1\blur(desenfoque)\fad(entrada,salida)",
                 borde="1.5r", desenfoque="0.25r", entrada=80, salida=80)


SETTING = re.compile(r"^([A-Za-z_]\w*)([ \t]*=[ \t]*)(-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:[rf]|l[io][sw]?|mid[12])?|true|false)([ \t]*;?[ \t]*)$", re.M | re.ASCII)


def signature(fields, variables):
    data = "\0".join([fields[0], fields[2], *fields[11:30], variables, fields[31]]).encode()
    value = 0
    for byte in data:
        value = (value * 65599 + byte) & 0xFFFFFFFF
    return f"{len(data)}-{zlib.adler32(data)}-{value}"


def settings(fields):
    return [(m[1], m[3]) for m in SETTING.finditer(fields[30])]


def placeholder(match):
    value = match[3]
    suffix = re.search(r"(?:[rf]|l[io][sw]?|mid[12])$", value)
    unit = "bool" if value in ("true", "false") else suffix[0] if suffix else ""
    return match[1] + match[2] + "?" + unit + match[4]


def formula_keys(fields):
    yield signature(fields, fields[30]), {}
    original = settings(fields)
    if original and len(dict(original)) == len(original):
        masked = SETTING.sub(placeholder, fields[30])
        yield "*" + signature(fields, masked), dict(original)


def migration(fields, original):
    current = settings(fields)
    defaults = []
    if "dealy2" in original and "delay2" not in original and "delay2" in dict(current):
        original = original.copy()
        original["delay2"] = original.pop("dealy2")
        defaults.append("dealy2>delay2")
    for name, old in original.items():
        values = [v for k, v in current if k == name]
        if len(values) > 1:
            raise ValueError(f"El parámetro {name} se repite en {fields[1]}")
        if values != [old]:
            defaults.append(f"{name}={old}")

    def replace(m):
        return placeholder(m) if m[1] in original else m[0]

    return (*fields[11:30], SETTING.sub(replace, fields[30]), " ".join(defaults))


def previous_formulas(items):
    prior = {}
    for line in (ROOT / "0.1.0.tsv").read_text(encoding="utf-8").splitlines():
        mode, name, key, *mask = line.split("\t")
        prior[mode, name] = [(key, {})]
        if mask:
            masked, *values = mask
            prior[mode, name].append((masked, dict(v.split("=") for v in values)))
    aliases = {}
    active = set()
    for i, (fields, source) in enumerate(items, 1):
        active.update(key for key, _ in formula_keys(fields))
        keys = prior.pop(tuple(fields[:2]), [])
        if source and source[11:31] != fields[11:31]:
            keys.extend(formula_keys(source))
        for key, original in keys:
            target = migration(fields, original)
            _, other = aliases.setdefault(key, (i, target))
            if other != target:
                aliases[key] = None, None
    if prior:
        raise ValueError(f"Falta el efecto de destino para {next(iter(prior))}")
    history = []
    for key, (i, target) in aliases.items():
        if not i or key in active and key.startswith("*"):
            continue
        prefix = "+" if key in active else ""
        defaults = "\t" + target[-1] if target[-1] else ""
        history.append(f"{prefix}{key}\t{i}{defaults}\n")
    return "".join(history).encode()


def library():
    items = [(correct(row.copy()), row) for row in records()]
    items.extend((row, None) for row in originals())
    items.sort(key=lambda pair: (pair[0][0], pair[0][1].lower()))
    index = bytearray()
    body = bytearray()
    for fields, _ in items:
        data = encode(fields)
        index.extend(encode([*fields[:2], str(len(body)), str(len(data)), str(zlib.adler32(data))]))
        index.extend(b"\n")
        body.extend(data)
    if not items:
        raise ValueError("El catálogo está vacío")
    history = previous_formulas(items)
    notice = (ROOT / "NOTICE").read_bytes()
    header = (f"KFX3\t{zlib.adler32(index)}\t{len(items)}\t{len(index)}\t{len(body)}"
              f"\t{len(notice)}\t{zlib.adler32(notice)}\t{len(history)}\t{zlib.adler32(history)}\n")
    return header.encode() + index + body + history + notice


def compile_engine(target, work):
    triple, abi = TARGETS[target]
    ir = work / target
    binary = work / (target + (".exe" if target.startswith("windows") else ".bin"))
    subprocess.run(["blood", "build", "--frozen", "--target", triple, "--emit", "ir", "-o", ir],
                   cwd=ROOT / "engine", env={**os.environ, "BLOOD_CPU": "generic",
                                            "MACOSX_DEPLOYMENT_TARGET": "14.4"}, check=True)
    cmd = ["zig", "cc", "-target", abi, "-O2", "-Wno-override-module", "-s"]
    cmd.extend(sorted(ir.glob("*.ll")))
    if target.startswith("windows"):
        cmd.extend(sorted(ir.glob("*.res")))
        cmd += ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                "-lws2_32", "-lbcrypt", "-luserenv", "-lapi-ms-win-core-synch-l1-2-0"]
    elif target.startswith("macos"):
        linker = shutil.which("ld64.lld") or shutil.which("ld64.lld-19")
        if linker:
            cmd.remove("-s")
            subprocess.run([*cmd, "-c"], cwd=ir, check=True)
            zig = json.loads(subprocess.check_output(["zig", "env"]))
            sdk = Path(zig["lib_dir"]).resolve() / "libc/darwin"
            arch = "arm64" if target.endswith("arm64") else "x86_64"
            subprocess.run([linker, "-arch", arch, "-platform_version", "macos", "14.4", "15.0",
                            "-L" + str(sdk), "-lSystem", "-adhoc_codesign", "-no_uuid", "-S", "-x",
                            *sorted(ir.glob("*.o")), "-o", binary], cwd=ir, check=True)
            return binary.read_bytes()
        if not shutil.which("codesign"):
            raise SystemExit("Para macOS instala ld64.lld (LLVM 19) o usa codesign en un Mac.")
    elif target.startswith("linux"):
        cmd.append("-static")
    subprocess.run([*cmd, "-o", binary], cwd=work, check=True)
    if target.startswith("macos"):
        subprocess.run(["codesign", "--force", "--sign", "-", binary], check=True)
    return binary.read_bytes()


def universal(slices):
    header = bytearray(struct.pack(">II", 0xCAFEBABE, len(slices)))
    body = bytearray(8 + 20 * len(slices))
    for data in slices:
        magic, cpu, subtype = struct.unpack_from("<III", data)
        if magic != 0xFEEDFACF:
            raise ValueError("Se esperaba un ejecutable Mach-O de 64 bits")
        body.extend(bytes(-len(body) % 16384))
        header.extend(struct.pack(">IIIII", cpu, subtype, len(body), len(data), 14))
        body.extend(data)
    body[:len(header)] = header
    return bytes(body)


def package(out, target, binary, catalog):
    dest = out / f"Kara-Effector-Keres-{target}.zip"
    exe = "ke-k" + (".exe" if target.startswith("windows") else "")
    bridge = BRIDGE.read_bytes()
    with tempfile.TemporaryDirectory(dir=out) as folder:
        temporary = Path(folder) / dest.name
        with zipfile.ZipFile(temporary, "w") as archive:
            for name, data, mode in (
                ("autoload/" + BRIDGE.name, bridge, 0o644),
                ("include/kite/" + exe, binary, 0o755),
                ("include/kite/effects.kfx", catalog, 0o644),
            ):
                item = zipfile.ZipInfo("automation/" + name)
                item.create_system = 3
                item.external_attr = (0o100000 | mode) << 16
                archive.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        temporary.replace(dest)
    print(dest, flush=True)


def main():
    parser = argparse.ArgumentParser(description="Compila Kara Effector Keres y crea los paquetes portables.")
    parser.add_argument("target", choices=[*TARGETS, "macos-universal", "all"])
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    catalog = library()
    subprocess.run(["blood", "pkg", "fetch"], cwd=ROOT / "engine", check=True)
    for target in (PACKAGES if args.target == "all" else [args.target]):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder).resolve()
            if target == "macos-universal":
                binary = universal([compile_engine(t, work) for t in ("macos-x64", "macos-arm64")])
            else:
                binary = compile_engine(target, work)
            package(out, target, binary, catalog)


if __name__ == "__main__":
    main()
