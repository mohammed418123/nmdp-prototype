"""Minimal PNG writer (QR codes) and PNG/JPEG size reader. Standard library only."""
import struct
import zlib

_SIG = b"\x89PNG\r\n\x1a\n"


def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def qr_matrix(text):
    """Return the QR module matrix (list of rows of bools, True = dark), no border."""
    import qrcode
    qr = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(text)
    qr.make(fit=True)
    return [[bool(v) for v in row] for row in qr.get_matrix()]


def matrix_png(matrix, scale=4, border=2):
    """Encode a bool matrix as a 1-bit greyscale PNG (dark modules black)."""
    scale = max(1, int(scale))
    border = max(0, int(border))
    n_rows = len(matrix)
    n_cols = len(matrix[0]) if n_rows else 0
    w = (n_cols + 2 * border) * scale
    h = (n_rows + 2 * border) * scale
    raw = bytearray()
    blank = [False] * (n_cols + 2 * border)
    for y in range(n_rows + 2 * border):
        my = y - border
        if 0 <= my < n_rows:
            mods = [False] * border + list(matrix[my]) + [False] * border
        else:
            mods = blank
        bits = []
        for m in mods:
            bits.extend([0 if m else 1] * scale)  # 1 = white, 0 = black
        line = bytearray()
        for i in range(0, len(bits), 8):
            byte = 0
            chunk = bits[i:i + 8]
            for j, b in enumerate(chunk):
                byte |= b << (7 - j)
            if len(chunk) < 8:  # pad with white
                for j in range(len(chunk), 8):
                    byte |= 1 << (7 - j)
            line.append(byte)
        row = b"\x00" + bytes(line)
        for _ in range(scale):
            raw += row
    ihdr = struct.pack(">IIBBBBB", w, h, 1, 0, 0, 0, 0)
    return (_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _chunk(b"IEND", b""))


def qr_png(text, scale=4, border=2):
    """Return PNG bytes of a black/white QR code for `text`."""
    return matrix_png(qr_matrix(str(text)), scale=scale, border=border)


def image_kind(data):
    if data[:8] == _SIG:
        return "png"
    if data[:2] == b"\xff\xd8":
        return "jpeg"
    return None


def image_size(data):
    """Return (width_px, height_px) of PNG or JPEG bytes. Raises ValueError otherwise."""
    kind = image_kind(data)
    if kind == "png":
        if len(data) < 24 or data[12:16] != b"IHDR":
            raise ValueError("bad PNG")
        return struct.unpack(">II", data[16:24])
    if kind == "jpeg":
        i = 2
        n = len(data)
        while i < n:
            while i < n and data[i] != 0xFF:
                i += 1
            while i < n and data[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = data[i]
            i += 1
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                continue
            if marker == 0xD9:
                break
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", data[i:i + 2])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                          0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 3:i + 7])
                return w, h
            i += seg_len
        raise ValueError("JPEG size not found")
    raise ValueError("unsupported image (PNG or JPEG expected)")
