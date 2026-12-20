"""纯 Python 二维码编码（字节模式、纠错等级 M、版本 1-10 自动），输出内联 SVG。

项目约束不新增第三方依赖，而阿里云盘网页版扫码登录只会返回一段待编码的
URL 文本（codeContent），没有现成二维码图片地址，因此这里按 ISO/IEC 18004
实现最小可用编码器：字节模式 + 纠错 M（覆盖到版本 10 的 213 字节，足够放下
扫码 URL）+ 固定掩码 0（掩码只影响可读性优化，任何合法掩码都能被识别）。

只生成 SVG 字符串用于页面内嵌展示，不落盘、不做图片格式转换。
"""
from typing import Dict, List, Optional, Sequence, Tuple


# 纠错等级 M 的分块表：version -> ((块数, 每块总码字数, 每块数据码字数), ...)
_RS_BLOCKS_M: Dict[int, Tuple[Tuple[int, int, int], ...]] = {
    1: ((1, 26, 16),),
    2: ((1, 44, 28),),
    3: ((1, 70, 44),),
    4: ((2, 50, 32),),
    5: ((2, 67, 43),),
    6: ((4, 43, 27),),
    7: ((4, 49, 31),),
    8: ((2, 60, 38), (2, 61, 39)),
    9: ((3, 58, 36), (2, 59, 37)),
    10: ((4, 69, 43), (1, 70, 44)),
}

# 定位校正图形中心坐标（版本 1 没有）
_ALIGN_POSITIONS: Dict[int, Tuple[int, ...]] = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
}

_MASK_PATTERN = 0
_ECL_M_FORMAT_BITS = 0  # 纠错等级 M 的格式信息高位（L=1, M=0, Q=3, H=2）

# GF(256) 指数 / 对数表（本原多项式 x^8 + x^4 + x^3 + x^2 + 1）
_EXP_TABLE = [0] * 256
_LOG_TABLE = [0] * 256


def _init_gf_tables() -> None:
    for i in range(8):
        _EXP_TABLE[i] = 1 << i
    for i in range(8, 256):
        _EXP_TABLE[i] = (
            _EXP_TABLE[i - 4] ^ _EXP_TABLE[i - 5] ^ _EXP_TABLE[i - 6] ^ _EXP_TABLE[i - 8]
        )
    for i in range(255):
        _LOG_TABLE[_EXP_TABLE[i]] = i


_init_gf_tables()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP_TABLE[(_LOG_TABLE[a] + _LOG_TABLE[b]) % 255]


def _rs_generator_poly(ec_count: int) -> List[int]:
    poly = [1]
    for i in range(ec_count):
        nxt = [0] * (len(poly) + 1)
        factor = _EXP_TABLE[i % 255]
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, factor)
        poly = nxt
    return poly


def _rs_remainder(data: Sequence[int], ec_count: int) -> List[int]:
    gen = _rs_generator_poly(ec_count)
    rem = list(data) + [0] * ec_count
    for i in range(len(data)):
        coef = rem[i]
        if coef:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data):]


def _bch_type_info(data: int) -> int:
    value = data << 10
    divisor = (1 << 10) | (1 << 8) | (1 << 5) | (1 << 4) | (1 << 2) | (1 << 1) | 1
    while value.bit_length() >= divisor.bit_length():
        value ^= divisor << (value.bit_length() - divisor.bit_length())
    return ((data << 10) | value) ^ 0x5412


def _bch_version_number(version: int) -> int:
    value = version << 12
    divisor = (1 << 12) | (1 << 11) | (1 << 10) | (1 << 9) | (1 << 8) | (1 << 5) | (1 << 2) | 1
    while value.bit_length() >= divisor.bit_length():
        value ^= divisor << (value.bit_length() - divisor.bit_length())
    return (version << 12) | value


def _data_codeword_count(version: int) -> int:
    return sum(count * data for count, _total, data in _RS_BLOCKS_M[version])


def _choose_version(byte_length: int) -> int:
    for version in range(1, 11):
        count_bits = 8 if version < 10 else 16
        needed_bits = 4 + count_bits + byte_length * 8
        if needed_bits <= _data_codeword_count(version) * 8:
            return version
    raise ValueError("二维码内容过长（最大支持 213 字节）")


def _encode_codewords(raw: bytes, version: int) -> List[int]:
    bits: List[int] = []

    def put(value: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            bits.append((value >> shift) & 1)

    put(0b0100, 4)  # 字节模式
    put(len(raw), 8 if version < 10 else 16)
    for byte in raw:
        put(byte, 8)

    limit = _data_codeword_count(version) * 8
    bits.extend([0] * min(4, limit - len(bits)))
    while len(bits) % 8:
        bits.append(0)

    codewords = [
        sum(bits[i + j] << (7 - j) for j in range(8))
        for i in range(0, len(bits), 8)
    ]
    pad_index = 0
    while len(codewords) * 8 < limit:
        codewords.append(0xEC if pad_index % 2 == 0 else 0x11)
        pad_index += 1

    data_blocks: List[List[int]] = []
    ec_blocks: List[List[int]] = []
    offset = 0
    for count, total, data_count in _RS_BLOCKS_M[version]:
        ec_count = total - data_count
        for _ in range(count):
            chunk = codewords[offset:offset + data_count]
            offset += data_count
            data_blocks.append(chunk)
            ec_blocks.append(_rs_remainder(chunk, ec_count))

    result: List[int] = []
    for index in range(max(len(block) for block in data_blocks)):
        for block in data_blocks:
            if index < len(block):
                result.append(block[index])
    for index in range(max(len(block) for block in ec_blocks)):
        for block in ec_blocks:
            if index < len(block):
                result.append(block[index])
    return result


def _mask(row: int, col: int) -> bool:
    if _MASK_PATTERN == 0:
        return (row + col) % 2 == 0
    if _MASK_PATTERN == 1:
        return row % 2 == 0
    if _MASK_PATTERN == 2:
        return col % 3 == 0
    if _MASK_PATTERN == 3:
        return (row + col) % 3 == 0
    if _MASK_PATTERN == 4:
        return (row // 2 + col // 3) % 2 == 0
    if _MASK_PATTERN == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if _MASK_PATTERN == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    return ((row + col) % 2 + (row * col) % 3) % 2 == 0


def _place_function_patterns(matrix: List[List[Optional[bool]]], n: int, version: int) -> None:
    def put(row: int, col: int, dark: bool) -> None:
        if 0 <= row < n and 0 <= col < n:
            matrix[row][col] = dark

    def finder(row0: int, col0: int) -> None:
        for r in range(-1, 8):
            for c in range(-1, 8):
                dark = (
                    0 <= r <= 6 and c in (0, 6)
                    or 0 <= c <= 6 and r in (0, 6)
                    or 2 <= r <= 4 and 2 <= c <= 4
                )
                put(row0 + r, col0 + c, dark)

    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)

    # 校正图形必须先于时序图形放置：v7+ 的中心会落在第 6 行/列上，
    # 先画时序会让校正图形被误判为已占用而整体跳过（参考实现对时序同样是「已有则跳过」）。
    positions = _ALIGN_POSITIONS[version]
    for row in positions:
        for col in positions:
            if matrix[row][col] is not None:
                continue
            for r in range(-2, 3):
                for c in range(-2, 3):
                    dark = abs(r) == 2 or abs(c) == 2 or (r == 0 and c == 0)
                    put(row + r, col + c, dark)

    for r in range(8, n - 8):
        put(r, 6, r % 2 == 0)
    for c in range(8, n - 8):
        put(6, c, c % 2 == 0)


def _place_format_info(matrix: List[List[Optional[bool]]], n: int, version: int) -> None:
    bits = _bch_type_info((_ECL_M_FORMAT_BITS << 3) | _MASK_PATTERN)
    for i in range(15):
        mod = ((bits >> i) & 1) == 1
        if i < 6:
            matrix[i][8] = mod
        elif i < 8:
            matrix[i + 1][8] = mod
        else:
            matrix[n - 15 + i][8] = mod
    for i in range(15):
        mod = ((bits >> i) & 1) == 1
        if i < 8:
            matrix[8][n - i - 1] = mod
        elif i < 9:
            matrix[8][15 - i - 1 + 1] = mod
        else:
            matrix[8][15 - i - 1] = mod
    matrix[n - 8][8] = True  # 固定的暗模块

    if version >= 7:
        vbits = _bch_version_number(version)
        for i in range(18):
            mod = ((vbits >> i) & 1) == 1
            matrix[i // 3][i % 3 + n - 11] = mod
        for i in range(18):
            mod = ((vbits >> i) & 1) == 1
            matrix[i % 3 + n - 11][i // 3] = mod


def build_qr_matrix(text: str) -> List[List[bool]]:
    """把文本编码为字节模式 QR 矩阵（不含静区），True 表示黑块。"""
    raw = str(text or "").encode("utf-8")
    if not raw:
        raise ValueError("二维码内容不能为空")
    version = _choose_version(len(raw))
    codewords = _encode_codewords(raw, version)
    n = version * 4 + 17
    matrix: List[List[Optional[bool]]] = [[None] * n for _ in range(n)]

    _place_function_patterns(matrix, n, version)
    _place_format_info(matrix, n, version)

    data_bits: List[int] = []
    for byte in codewords:
        for shift in range(7, -1, -1):
            data_bits.append((byte >> shift) & 1)

    inc = -1
    row = n - 1
    bit_index = 7
    byte_index = 0
    for col_start in range(n - 1, 0, -2):
        if col_start <= 6:
            col_start -= 1
        cols = (col_start, col_start - 1)
        while True:
            for col in cols:
                if matrix[row][col] is None:
                    dark = False
                    if byte_index < len(codewords):
                        dark = ((codewords[byte_index] >> bit_index) & 1) == 1
                    if _mask(row, col):
                        dark = not dark
                    matrix[row][col] = dark
                    bit_index -= 1
                    if bit_index == -1:
                        byte_index += 1
                        bit_index = 7
            row += inc
            if row < 0 or row >= n:
                row -= inc
                inc = -inc
                break
    return [[bool(cell) for cell in row] for row in matrix]


def build_qr_svg(text: str, border: int = 4) -> str:
    """生成内联 SVG 二维码（白底黑块、带静区，viewBox 以模块为单位）。"""
    matrix = build_qr_matrix(text)
    n = len(matrix)
    margin = max(0, int(border))
    size = n + margin * 2
    segments: List[str] = []
    for row, values in enumerate(matrix):
        for col, dark in enumerate(values):
            if dark:
                segments.append(f"M{col + margin} {row + margin}h1v1h-1z")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'width="100%" height="100%" shape-rendering="crispEdges" role="img" aria-label="二维码">'
        f'<rect width="{size}" height="{size}" fill="#ffffff"/>'
        f'<path d="{"".join(segments)}" fill="#000000"/>'
        f"</svg>"
    )
