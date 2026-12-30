"""生成 PWA 图标（一次性工具，需 Pillow）。输出 192/512/180（apple-touch-icon）三张 PNG。"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).parent / "web" / "icons"
ACCENT = (37, 99, 235)  # 与界面 --accent 一致
SIZES = {"icon-192.png": 192, "icon-512.png": 512, "apple-touch-icon.png": 180}


def draw_icon(size: int, maskable: bool = False) -> Image.Image:
    img = Image.new("RGB", (size, size), ACCENT)
    d = ImageDraw.Draw(img)
    # 白色对话气泡：圆角矩形 + 小尾巴 + 声波弧线
    scale = size / 512
    if maskable:
        d.rounded_rectangle(
            [size * 0.22, size * 0.24, size * 0.78, size * 0.66],
            radius=size * 0.08,
            fill=(255, 255, 255),
        )
        d.polygon([(size * 0.32, size * 0.62), (size * 0.44, size * 0.62), (size * 0.32, size * 0.76)], fill=(255, 255, 255))
        arc_box = [size * 0.40, size * 0.36, size * 0.60, size * 0.54]
        d.arc(arc_box, start=300, end=60, fill=ACCENT, width=max(2, int(size * 0.03)))
    else:
        d.rounded_rectangle(
            [size * 0.16, size * 0.18, size * 0.84, size * 0.60],
            radius=size * 0.1,
            fill=(255, 255, 255),
        )
        d.polygon([(size * 0.26, size * 0.56), (size * 0.42, size * 0.56), (size * 0.26, size * 0.72)], fill=(255, 255, 255))
        arc_box = [size * 0.36, size * 0.30, size * 0.64, size * 0.48]
        d.arc(arc_box, start=300, end=60, fill=ACCENT, width=max(2, int(size * 0.04)))
    return img


def main() -> None:
    OUT.mkdir(exist_ok=True)
    draw_icon(512).save(OUT / "icon-512.png")
    draw_icon(192).save(OUT / "icon-192.png")
    draw_icon(180, maskable=True).save(OUT / "apple-touch-icon.png")
    for name in SIZES:
        print(f"生成 {OUT / name}")


if __name__ == "__main__":
    main()
