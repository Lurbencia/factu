"""Ícono de Factu: un ticket con la E de las facturas de exportación. Colores planos."""
import sys
from PIL import Image, ImageDraw

E = 4  # se dibuja grande y se achica para suavizar bordes
VERDE, TINTA, BLANCO = (0, 190, 92), (10, 46, 30), (255, 255, 255)
LADO = 1024 * E
p = lambda puntos: [(x * E, y * E) for x, y in puntos]
r = lambda *v: [n * E for n in v]

img = Image.new("RGBA", (LADO, LADO), (0, 0, 0, 0))
ImageDraw.Draw(img).rounded_rectangle(r(100, 100, 924, 924), radius=185 * E, fill=VERDE)

def ticket(color, dx=0, dy=0):
    capa = Image.new("RGBA", img.size, (0, 0, 0, 0))
    borde = [(292, 232), (732, 232), (732, 760)]
    dientes = 5
    paso = 440 / dientes
    for i in range(dientes):  # borde inferior cortado, como un ticket
        borde += [(732 - paso * (i + .5), 812), (732 - paso * (i + 1), 760)]
    ImageDraw.Draw(capa).polygon(p([(x + dx, y + dy) for x, y in borde]), fill=color)
    return capa

papel = ticket(BLANCO)
d = ImageDraw.Draw(papel)
for caja in ((386, 316, 456, 600), (386, 316, 638, 382), (386, 425, 596, 491), (386, 534, 638, 600)):
    d.rectangle(r(*caja), fill=TINTA)
d.rectangle(r(386, 660, 638, 692), fill=VERDE)

junto = Image.alpha_composite(ticket(TINTA, 26, 28), papel)  # sombra sólida
junto = junto.rotate(7, resample=Image.BICUBIC, center=(512 * E, 522 * E))
img = Image.alpha_composite(img, junto)
img.resize((1024, 1024), Image.LANCZOS).save(sys.argv[1])
