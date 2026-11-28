
"""Compose the Melody in Frame entry image.

Reads the captured "Your Melody" card (card.png, kept beside this file),
scales it to 984 px wide, centres it on a 1024x1024 deep-navy canvas and
writes the result as entry.png in the output directory.

Pure standard library: the PNG codec below is built on struct and zlib
only, so the program runs in the bare sandbox with no packages to install.
"""

import os
import struct
import sys
import zlib

CANVAS = 1024
CARD_WIDTH = 984
BACKGROUND = (12, 23, 57)


def _paeth(a, b, c):
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter(raw, width, height, channels):
    """Undo the per-row PNG filters; return a list of bytearray rows."""
    stride = width * channels
    rows = []
    prev = bytearray(stride)
    pos = 0
    for _ in range(height):
        ftype = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + stride])
        pos += stride
        if ftype == 0:
            pass
        elif ftype == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                line[i] = (line[i] + _paeth(a, b, c)) & 0xFF
        else:
            raise ValueError("unknown PNG row filter %d" % ftype)
        rows.append(line)
        prev = line
    return rows


def decode_png_rgb(data):
    """Decode an 8-bit PNG to (width, height, RGB rows).

    Handles colour type 2 (RGB) directly and type 6 (RGBA) by dropping
    the alpha channel; anything else is rejected.
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("card.png is not a PNG file")
    width = height = colortype = bitdepth = None
    interlace = 0
    idat = bytearray()
    pos = 8
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if ctype == b"IHDR":
            width, height, bitdepth, colortype, _c, _f, interlace = struct.unpack(
                ">IIBBBBB", body
            )
        elif ctype == b"IDAT":
            idat += body
        elif ctype == b"IEND":
            break
        pos += 12 + length
    if width is None or bitdepth != 8 or interlace != 0:
        raise ValueError("unsupported PNG header")
    channels = {2: 3, 6: 4}.get(colortype)
    if channels is None:
        raise ValueError("unsupported PNG colour type %d" % colortype)
    rows = _unfilter(zlib.decompress(bytes(idat)), width, height, channels)
    if channels == 3:
        return width, height, rows
    rgb_rows = []
    for line in rows:
        out = bytearray(width * 3)
        out[0::3] = line[0::4]
        out[1::3] = line[1::4]
        out[2::3] = line[2::4]
        rgb_rows.append(out)
    return width, height, rgb_rows


def scale_area(rows, sw, sh, dw, dh):
    """Resize RGB rows from (sw, sh) to (dw, dh) by area averaging.

    Each output pixel averages the source rectangle it covers, with
    edge pixels weighted by the fraction that falls inside. For a
    downscale like this one it keeps thin strokes and small text
    crisper than point sampling does.
    """
    out = []
    for dy in range(dh):
        ya = dy * sh / dh
        yb = (dy + 1) * sh / dh
        line = bytearray(dw * 3)
        for dx in range(dw):
            xa = dx * sw / dw
            xb = (dx + 1) * sw / dw
            acc0 = acc1 = acc2 = 0.0
            total = 0.0
            sy = int(ya)
            while sy < yb:
                wy = min(yb, sy + 1.0) - max(ya, float(sy))
                if wy > 0.0:
                    row = rows[sy]
                    sx = int(xa)
                    while sx < xb:
                        wx = min(xb, sx + 1.0) - max(xa, float(sx))
                        if wx > 0.0:
                            w = wx * wy
                            i = sx * 3
                            acc0 += row[i] * w
                            acc1 += row[i + 1] * w
                            acc2 += row[i + 2] * w
                            total += w
                        sx += 1
                sy += 1
            o = dx * 3
            line[o] = int(acc0 / total + 0.5)
            line[o + 1] = int(acc1 / total + 0.5)
            line[o + 2] = int(acc2 / total + 0.5)
        out.append(line)
    return out


def encode_png(width, height, rows):
    """Encode RGB rows as a PNG with filter-0 rows and zlib deflate."""

    def chunk(ctype, body):
        return (
            struct.pack(">I", len(body))
            + ctype
            + body
            + struct.pack(">I", zlib.crc32(ctype + body) & 0xFFFFFFFF)
        )

    raw = bytearray()
    for line in rows:
        raw.append(0)
        raw += line
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def compose(card_rows, card_w, card_h):
    """Scale the card and centre it on the filled square canvas."""
    target_h = int(card_h * CARD_WIDTH / card_w + 0.5)
    scaled = scale_area(card_rows, card_w, card_h, CARD_WIDTH, target_h)
    bg_row = bytearray(bytes(BACKGROUND) * CANVAS)
    canvas = [bytearray(bg_row) for _ in range(CANVAS)]
    x0 = (CANVAS - CARD_WIDTH) // 2
    y0 = (CANVAS - target_h) // 2
    for j, line in enumerate(scaled):
        canvas[y0 + j][x0 * 3:(x0 + CARD_WIDTH) * 3] = line
    return canvas


def main(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "card.png"), "rb") as fh:
        card_w, card_h, card_rows = decode_png_rgb(fh.read())
    blob = encode_png(CANVAS, CANVAS, compose(card_rows, card_w, card_h))
    out_dir = argv[1] if len(argv) > 1 else "/output"
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "entry.png")
    with open(out_path, "wb") as fh:
        fh.write(blob)
    print("wrote %s (%d bytes)" % (out_path, len(blob)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
