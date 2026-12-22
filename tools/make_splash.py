"""產生 splash.png：onefile exe 啟動時要先解壓縮（約 5 秒），PyInstaller Splash 先顯示這張圖蓋住等待。

用法：python tools/make_splash.py（build_exe.bat 每次打包前會自動跑）。主視窗出現後 main.py 會呼叫 pyi_splash.close()。
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H, SS = 520, 260, 2
BG_TOP, BG_BOT = (16, 28, 46), (5, 10, 18)
HOLO = [(77, 159, 255), (168, 85, 247), (255, 95, 162)]


def font(size, bold=True):
    for p in ((r"C:\Windows\Fonts\msjhbd.ttc" if bold else r"C:\Windows\Fonts\msjh.ttc"),
              r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def main():
    w, h = W * SS, H * SS
    img = Image.new("RGB", (1, 256))
    for y in range(256):
        img.putpixel((0, y), lerp(BG_TOP, BG_BOT, y / 255))
    img = img.resize((w, h), Image.BICUBIC).convert("RGBA")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w - 1, h - 1), outline=(0, 170, 212), width=2 * SS)
    icon = Image.open(ROOT / "icon.png").convert("RGBA").resize((150 * SS, 150 * SS), Image.LANCZOS)
    img.alpha_composite(icon, (40 * SS, 55 * SS))
    # 標題：全息漸層字
    title = "AlphaScope"
    f1 = font(40 * SS)
    box = d.textbbox((0, 0), title, font=f1)
    tw, th = box[2] - box[0], box[3] - box[1]
    grad = Image.new("RGBA", (tw, th + box[1]))
    for x in range(tw):
        t = x / max(1, tw - 1)
        c = lerp(HOLO[0], HOLO[1], t * 2) if t < 0.5 else lerp(HOLO[1], HOLO[2], (t - 0.5) * 2)
        ImageDraw.Draw(grad).line([(x, 0), (x, th + box[1])], fill=c + (255,))
    mask = Image.new("L", grad.size, 0)
    ImageDraw.Draw(mask).text((-box[0], 0), title, font=f1, fill=255)
    img.paste(grad, (215 * SS, 70 * SS), mask)
    d.text((217 * SS, 128 * SS), "量化研究室", font=font(22 * SS), fill=(221, 238, 255))
    d.text((217 * SS, 172 * SS), "啟動中，請稍候…", font=font(14 * SS, bold=False), fill=(107, 130, 153))
    img = img.resize((W, H), Image.LANCZOS).convert("RGB")
    img.save(ROOT / "splash.png")
    print("splash.png 已產生")


if __name__ == "__main__":
    main()
