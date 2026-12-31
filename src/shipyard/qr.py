"""QR codes (ISO/IEC 18004), of the standard library alone: bytes, error correction M (a seventh of it may be unreadable),
versions 1 to 10 (up to 213 bytes: a link). modules(text): its squares; svg(text), terminal(text): drawn."""

from __future__ import annotations

# error correction M, by version: (its codewords per block, [(blocks, data codewords of each)])
BLOCKS = [None, (10, [(1, 16)]), (16, [(1, 28)]), (26, [(1, 44)]), (18, [(2, 32)]), (24, [(2, 43)]), (16, [(4, 27)]), (18, [(4, 31)]),
          (22, [(2, 38), (2, 39)]), (22, [(3, 36), (2, 37)]), (26, [(4, 43), (1, 44)])]
ALIGN = [None, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]]  # (the small squares' centres)
MASKS = [lambda y, x: (y + x) % 2 == 0, lambda y, x: y % 2 == 0, lambda y, x: x % 3 == 0, lambda y, x: (y + x) % 3 == 0,
         lambda y, x: (y // 2 + x // 3) % 2 == 0, lambda y, x: y * x % 2 + y * x % 3 == 0,
         lambda y, x: (y * x % 2 + y * x % 3) % 2 == 0, lambda y, x: ((y + x) % 2 + y * x % 3) % 2 == 0]
QUIET = 4  # squares left white around it

# the field of 256 elements (x^8 + x^4 + x^3 + x^2 + 1): powers of 2, their logarithms
EXP = [1]
for _ in range(254):
  EXP.append(EXP[-1] << 1 ^ (0x11D if EXP[-1] & 0x80 else 0))
LOG = {v: i for i, v in enumerate(EXP)}


def times(a: int, b: int) -> int:
  return EXP[(LOG[a] + LOG[b]) % 255] if a and b else 0


def correction(data: list[int], n: int) -> list[int]:
  """The n Reed-Solomon codewords of a block: the remainder of its division by (x - 1)(x - 2)(x - 4) …"""
  gen = [1]
  for i in range(n):
    gen = [a ^ times(b, EXP[i]) for a, b in zip([*gen, 0], [0, *gen])]
  rest = [*data, *[0] * n]
  for i in range(len(data)):
    if f := rest[i]:
      for j, g in enumerate(gen):
        rest[i + j] ^= times(g, f)
  return rest[len(data):]


def room(version: int) -> int:
  return sum(n * k for n, k in BLOCKS[version][1])


def codewords(data: bytes) -> tuple[int, list[int]]:
  """(The smallest version it fits in, its data and correction codewords as they are laid out: the blocks' in turns)."""
  for version in range(1, len(BLOCKS)):
    count = 8 if version < 10 else 16  # (bits of the length)
    if 4 + count + 8 * len(data) <= 8 * room(version):
      break
  else:
    raise ValueError(f"Too long for a QR code: {len(data)} bytes (at most {room(len(BLOCKS) - 1) - 3})")
  size = room(version)
  bits = f"{0b0100:04b}{len(data):0{count}b}" + "".join(f"{b:08b}" for b in data)
  bits += "0" * min(4, 8 * size - len(bits))
  bits += "0" * (-len(bits) % 8)
  words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
  words += [(0xEC, 0x11)[i % 2] for i in range(size - len(words))]
  n_ec, groups = BLOCKS[version]
  blocks, at = [], 0
  for n, k in groups:
    for _ in range(n):
      blocks.append(words[at:at + k])
      at += k
  ecs = [correction(b, n_ec) for b in blocks]
  return version, [b[i] for part in (blocks, ecs) for i in range(max(map(len, part))) for b in part if i < len(b)]


def bch(value: int, poly: int, n: int) -> int:
  """value and its n check bits."""
  rest = value << n
  while rest.bit_length() > n:
    rest ^= poly << (rest.bit_length() - n - 1)
  return value << n | rest


def frame(version: int) -> tuple[list, list]:
  """(The squares every code of this version has, the others light; which these are: no data there)."""
  size = 17 + 4 * version
  m, fixed = [[False] * size for _ in range(size)], [[False] * size for _ in range(size)]

  def put(y, x, dark):
    if 0 <= y < size and 0 <= x < size:
      m[y][x], fixed[y][x] = bool(dark), True
  for i in range(size):  # (the dotted lines)
    put(6, i, i % 2 == 0)
    put(i, 6, i % 2 == 0)
  for cy, cx in ((3, 3), (3, size - 4), (size - 4, 3)):  # (the three large squares, light around them)
    for dy in range(-4, 5):
      for dx in range(-4, 5):
        put(cy + dy, cx + dx, max(abs(dy), abs(dx)) not in (2, 4))
  a = ALIGN[version]
  for cy in a:
    for cx in a:
      if (cy, cx) not in ((6, 6), (6, a[-1]), (a[-1], 6)):
        for dy in range(-2, 3):
          for dx in range(-2, 3):
            put(cy + dy, cx + dx, max(abs(dy), abs(dx)) != 1)
  for i in range(9):  # (the format's places: written with the mask)
    put(8, i, m[8][i])
    put(i, 8, m[i][8])
    if i < 8:
      put(8, size - 1 - i, False)
      put(size - 1 - i, 8, i == 7)  # (the one always dark)
  if version >= 7:
    bits = bch(version, 0x1F25, 12)
    for i in range(18):
      put(size - 11 + i % 3, i // 3, bits >> i & 1)
      put(i // 3, size - 11 + i % 3, bits >> i & 1)
  return m, fixed


def put_format(m: list, mask: int):
  """The error correction (M: 00) and the mask, twice."""
  size, bits = len(m), bch(0b00 << 3 | mask, 0x537, 10) ^ 0x5412
  for i in range(15):
    dark = bool(bits >> i & 1)
    y, x = (i, 8) if i < 6 else (i + 1, 8) if i < 8 else (8, 7) if i == 8 else (8, 14 - i)
    m[y][x] = dark
    y, x = (8, size - 1 - i) if i < 8 else (size - 15 + i, 8)
    m[y][x] = dark


def penalty(m: list) -> int:
  """How hard it is to read (the standard's four rules): the mask with the least is taken."""
  size, lines, n = len(m), [*("".join("01"[d] for d in r) for r in m), *("".join("01"[d] for d in c) for c in zip(*m))], 0
  for s in lines:
    for run in s.replace("01", "0 1").replace("10", "1 0").split():
      n += len(run) - 2 if len(run) >= 5 else 0
    for p in ("10111010000", "00001011101"):
      n += 40 * sum(s.startswith(p, i) for i in range(size - 10))
  n += 3 * sum(m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1] for y in range(size - 1) for x in range(size - 1))
  dark = sum(map(sum, m))
  return n + 10 * (abs(20 * dark - 10 * size * size) // (size * size))


def modules(text: str, mask: int | None = None) -> list[list[bool]]:
  """The code of a text, row by row: True: dark. mask: this one, else the one read best."""
  version, words = codewords(text.encode())
  base, fixed = frame(version)
  size, bits = len(base), iter("".join(f"{w:08b}" for w in words))
  up, x = True, size - 1
  while x > 0:  # (two columns at a time from the right, up and down in turns)
    if x == 6:
      x -= 1
    for y in range(size - 1, -1, -1) if up else range(size):
      for c in (x, x - 1):
        if not fixed[y][c]:
          base[y][c] = next(bits, "0") == "1"
    up, x = not up, x - 2
  best = None
  for k in range(8) if mask is None else (mask,):
    m = [[d ^ (not fixed[y][c] and MASKS[k](y, c)) for c, d in enumerate(row)] for y, row in enumerate(base)]
    put_format(m, k)
    if best is None or penalty(m) < penalty(best):
      best = m
  return best


def svg(text: str) -> str:
  """As an SVG, dark on white in either theme, white around it; as large as its box."""
  m = modules(text)
  size, d = len(m) + 2 * QUIET, []
  for y, row in enumerate(m):
    x = 0
    while x < len(row):
      n = 1
      while x + n < len(row) and row[x + n] == row[x]:
        n += 1
      if row[x]:
        d.append(f"M{x + QUIET} {y + QUIET}h{n}v1h-{n}z")
      x += n
  return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges" role="img" aria-label="QR code">'
          f'<path fill="#fff" d="M0 0h{size}v{size}H0z"/><path fill="#000" d="{"".join(d)}"/></svg>')


def terminal(text: str) -> str:
  """In a terminal: two rows a line, black on white whatever its colours are."""
  m = modules(text)
  side, size = [False] * QUIET, len(m) + 2 * QUIET
  rows = [*[[False] * size] * QUIET, *([*side, *r, *side] for r in m), *[[False] * size] * (QUIET + size % 2)]
  return "\n".join("\x1b[38;2;0;0;0;48;2;255;255;255m" + "".join(" ▄▀█"[2 * a + b] for a, b in zip(rows[i], rows[i + 1])) + "\x1b[0m"
                   for i in range(0, len(rows) - 1, 2))
