"""Fixed QR version 4-L, byte mode, mask 0. One block of 80 data + 20 check bytes."""


def multiply(x, y):
    result = 0
    for _ in range(8):
        if y & 1:
            result ^= x
        y >>= 1
        x = (x << 1) ^ (0x11D if x & 128 else 0)
    return result


def codewords(data):
    if len(data) > 78:
        raise ValueError()
    bits = "0100" + format(len(data), "08b") + "".join(format(n, "08b") for n in data) + "0000"
    values = [int(bits[i:i+8], 2) for i in range(0, len(bits), 8)]
    values += [0xEC, 0x11] * 40
    values = values[:80]
    generator = [1]
    root = 1
    for _ in range(20):
        generator = [a ^ multiply(b, root) for a, b in zip(generator + [0], [0] + generator)]
        root = multiply(root, 2)
    buffer = values + [0] * 20
    for i in range(80):
        factor = buffer[i]
        for j, coeff in enumerate(generator):
            buffer[i + j] ^= multiply(coeff, factor)
    return values + buffer[80:]


def matrix(url):
    cells = [[None] * 33 for _ in range(33)]
    for cx, cy in [(3, 3), (29, 3), (3, 29)]:
        for y in range(max(0, cy - 4), min(33, cy + 5)):
            for x in range(max(0, cx - 4), min(33, cx + 5)):
                cells[y][x] = max(abs(x - cx), abs(y - cy)) in (0, 1, 3)
    for i in range(8, 25):
        cells[6][i] = cells[i][6] = i % 2 == 0
    for y in range(24, 29):
        for x in range(24, 29):
            cells[y][x] = max(abs(x - 26), abs(y - 26)) != 1
    for i in range(15):
        bit = bool(0x77C4 & (1 << i))
        cells[i if i < 6 else i + 1 if i < 8 else i + 18][8] = bit
        cells[8][32 - i if i < 8 else 7 if i == 8 else 14 - i] = bit
    cells[25][8] = True
    bits = iter("".join(format(n, "08b") for n in codewords(url.encode("ascii"))) + "0000000")
    for column in range(32, 0, -2):
        right = column if column > 6 else column - 1
        for y in (range(32, -1, -1) if column % 4 == 0 else range(33)):
            for x in (right, right - 1):
                if cells[y][x] is None:
                    cells[y][x] = (next(bits) == "1") ^ ((x + y) % 2 == 0)
    return ["".join("1" if value else "0" for value in row) for row in cells]
