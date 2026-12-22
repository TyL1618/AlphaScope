"""產生 AlphaScope 專屬圖示 icon.ico / icon.png（exe 檔案、視窗左上角、工作列共用）。

用法：python tools/make_icon.py        （在專案的 .venv 內跑；需要 Pillow，已列在 requirements.txt）

設計（Alpha + Scope）：
  - 深藍黑圓角方塊底（同程式暗色主題 BG_BASE），細的青色外框
  - 三根 K 棒（綠、紅、紅：台股紅漲）＋一條往右上的全息漸層走勢線（藍→紫→粉，同程式頁首漸層）
  - 右下一個放大鏡圈住走勢線的終點，代表「研究 / 看清楚」
  - 小尺寸（16/24px）會自動省略 K 棒細節，只留走勢線與鏡框，避免糊成一團
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SS = 1024                     # 超取樣畫布
SIZES = (16, 24, 32, 48, 64, 128, 256)

BG_TOP, BG_BOT = (16, 28, 46), (5, 10, 18)
BORDER = (0, 170, 212)
UP, DOWN = (255, 64, 96), (31, 214, 127)
HOLO = [(77, 159, 255), (168, 85, 247), (255, 95, 162)]
LENS = (0, 229, 255)


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _holo(t: float):
    return _lerp(HOLO[0], HOLO[1], t * 2) if t < 0.5 else _lerp(HOLO[1], HOLO[2], (t - 0.5) * 2)


def background(size: int) -> Image.Image:
    g = Image.new("RGB", (1, 256))
    for y in range(256):
        g.putpixel((0, y), _lerp(BG_TOP, BG_BOT, y / 255))
    return g.resize((size, size), Image.BICUBIC).convert("RGBA")


def draw(detail: bool, framed: bool = True) -> Image.Image:
    """framed=False：只畫內容（透明底、無外框），給手機滿版圖示疊在底色上用。"""
    s = SS
    img = background(s) if framed else Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if detail:
        # 淡格線
        for k in range(1, 4):
            y = s * (0.22 + 0.19 * k)
            d.line([(s * 0.12, y), (s * 0.88, y)], fill=(40, 70, 105, 255), width=int(s * 0.006))
        # K 棒（由左到右：跌、漲、漲）
        bars = [(0.22, 0.50, 0.66, 0.44, 0.74, DOWN), (0.36, 0.58, 0.42, 0.34, 0.64, UP),
                (0.50, 0.44, 0.30, 0.22, 0.52, UP)]
        w = s * 0.075
        for cx, o, c, hi, lo, col in bars:
            x = s * cx
            d.line([(x, s * hi), (x, s * lo)], fill=col, width=int(s * 0.016))
            top, bot = min(o, c), max(o, c)
            d.rounded_rectangle((x - w / 2, s * top, x + w / 2, s * bot), radius=int(s * 0.012), fill=col)
    # 走勢線（全息漸層 + 光暈）
    pts = [(0.12, 0.78), (0.28, 0.66), (0.42, 0.70), (0.56, 0.50), (0.68, 0.40)]
    pts = [(x * s, y * s) for x, y in pts]
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    lw = int(s * (0.035 if detail else 0.075))
    for i in range(len(pts) - 1):
        gd.line([pts[i], pts[i + 1]], fill=_holo(i / (len(pts) - 2)) + (200,), width=lw * 3, joint="curve")
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s * 0.025)))
    for i in range(len(pts) - 1):
        d.line([pts[i], pts[i + 1]], fill=_holo(i / (len(pts) - 2)), width=lw, joint="curve")
    for p in pts[1:-1]:
        r = lw / 2
        d.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=_holo(0.5))
    # 放大鏡
    cx, cy, r = s * 0.66, s * 0.42, s * (0.17 if detail else 0.21)
    ring = int(s * (0.045 if detail else 0.08))
    lens_glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(lens_glow).ellipse((cx - r, cy - r, cx + r, cy + r), outline=LENS + (170,), width=ring * 2)
    img.alpha_composite(lens_glow.filter(ImageFilter.GaussianBlur(s * 0.02)))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0, 229, 255, 34), outline=LENS, width=ring)
    hx, hy = cx + r * 0.72, cy + r * 0.72
    d.line([(hx, hy), (hx + s * 0.17, hy + s * 0.17)], fill=LENS, width=int(ring * 1.6))
    if not framed:
        return img
    # 外框 + 圓角遮罩
    d.rounded_rectangle((s * 0.012, s * 0.012, s * 0.988, s * 0.988), radius=int(s * 0.21),
                        outline=BORDER, width=int(s * (0.018 if detail else 0.04)))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=255)
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def full_bleed(size: int, scale: float) -> Image.Image:
    """滿版底色＋置中內容（不透明）：Android maskable 的安全區是中央 80%，iOS 會自己切圓角。"""
    inner = int(SS * scale)
    img = background(SS)
    img.alpha_composite(draw(True, framed=False).resize((inner, inner), Image.LANCZOS), ((SS - inner) // 2,) * 2)
    return img.resize((size, size), Image.LANCZOS).convert("RGB")


def build_web_icons(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    big = draw(True)
    for n in (192, 512):
        big.resize((n, n), Image.LANCZOS).save(out / f"icon-{n}.png")
    full_bleed(512, 0.84).save(out / "icon-maskable-512.png")
    full_bleed(180, 0.94).save(out / "apple-touch-icon.png")
    big.resize((48, 48), Image.LANCZOS).save(out / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])


def build_sizes() -> dict[int, Image.Image]:
    big, small = draw(True), draw(False)
    return {n: (big if n >= 32 else small).resize((n, n), Image.LANCZOS) for n in SIZES}


if __name__ == "__main__":
    imgs = build_sizes()
    draw(True).resize((256, 256), Image.LANCZOS).save(ROOT / "icon.png")
    first = imgs[256]
    first.save(ROOT / "icon.ico", sizes=[(n, n) for n in SIZES],
               append_images=[imgs[n] for n in SIZES if n != 256])
    build_web_icons(ROOT / "web" / "icons")
    print(f"web/icons（PWA）＋ icon.ico（{len(SIZES)} 種尺寸）/ icon.png 已產生")
    sys.exit(0)
