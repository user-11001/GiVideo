# -*- coding: utf-8 -*-
"""Генерирует assets/icon.ico — красный квадрат со скруглением и белым треугольником."""

import os

from PIL import Image, ImageDraw

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "assets", "icon.ico")
os.makedirs(os.path.dirname(OUT), exist_ok=True)

SIZE = 256
img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# скруглённый красный квадрат с лёгкой рамкой
r = 56
d.rounded_rectangle([8, 8, SIZE - 8, SIZE - 8], radius=r, fill=(230, 33, 23, 255),
                    outline=(150, 15, 10, 255), width=3)

# белая стрелка вниз в центре (иконка загрузки)
cx = SIZE // 2
# треугольник-плей
d.polygon([(cx - 38, 86), (cx - 38, 170), (cx + 52, 128)], fill=(255, 255, 255, 255))

sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
img.save(OUT, format="ICO", sizes=sizes)
print("icon written:", OUT)
