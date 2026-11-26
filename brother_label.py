"""Create a P-touch Editor Lite label from the AFM label template and a QR PDF."""

import argparse
from io import BytesIO
from pathlib import Path
import re
import struct
import subprocess

from PIL import Image, ImageOps


DEFAULT_TEMPLATE = Path(__file__).resolve().parent / "Pics AFM box" / "N_S09_Si.lbt"


def read_qr_pdf(pdf_path, page=1, crop=None):
    """Render a PDF page with Poppler and extract its QR or Micro QR raster.

    Crop coordinates are fractions of the page: left, top, right, bottom.
    """
    if page < 1:
        raise ValueError("The PDF page number must start at 1.")

    try:
        result = subprocess.run(
            ["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
             "-scale-to", "2400", "-gray", str(Path(pdf_path).resolve())],
            capture_output=True, check=True, timeout=30,
        )
    except FileNotFoundError as exc:
        raise ValueError("PDF import requires pdftoppm from Poppler.") from exc
    except subprocess.CalledProcessError as exc:
        details = exc.stderr.decode(errors="replace").strip()
        raise ValueError(f"Could not render PDF page {page}. {details}") from exc

    if not result.stdout:
        raise ValueError(f"The PDF has no page {page}.")

    with Image.open(BytesIO(result.stdout)) as image:
        if crop is not None:
            left, top, right, bottom = crop
            if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
                raise ValueError("Crop coordinates must describe a rectangle within the page.")
            image = image.crop((
                round(left * image.width), round(top * image.height),
                round(right * image.width), round(bottom * image.height),
            ))
        return qr_modules(image)


def has_finder(modules, x, y):
    for row in range(7):
        for column in range(7):
            distance = max(abs(row - 3), abs(column - 3))
            if (modules.getpixel((x + column, y + row)) == 0) != (distance != 2):
                return False
    return True


def qr_modules(image):
    """Recover the square module grid from an axis-aligned QR image."""
    binary = ImageOps.grayscale(image).point(lambda value: 0 if value < 128 else 255)
    bounds = ImageOps.invert(binary).getbbox()
    if bounds:
        symbol = binary.crop(bounds)
        for angle in (0, 90, 180, 270):
            oriented = symbol.rotate(angle, expand=True)
            width, height = oriented.size
            finder_width = next(
                (x for x in range(width) if oriented.getpixel((x, 0)) == 255), width
            )
            finder_height = next(
                (y for y in range(height) if oriented.getpixel((0, y)) == 255), height
            )
            if not finder_width or not finder_height:
                continue
            estimates = (width * 7 / finder_width, height * 7 / finder_height)
            sizes = (11, 13, 15, 17, *range(21, 178, 4))
            size = min(sizes, key=lambda candidate: max(abs(candidate - n) for n in estimates))
            if any(abs(size - n) > 2 for n in estimates) or size > min(width, height):
                continue
            modules = oriented.resize((size, size), Image.Resampling.NEAREST)
            if has_finder(modules, 0, 0) and (
                size <= 17 or (
                    has_finder(modules, size - 7, 0) and has_finder(modules, 0, size - 7)
                )
            ):
                return modules
    raise ValueError("Expected a single QR or Micro QR code. Use --crop to isolate it on the PDF page.")


def render_label(template, tip_class, modules):
    """Replace the template's one text block and one embedded BMP in memory."""
    tip_class = tip_class.strip()
    if not tip_class or any(not character.isprintable() for character in tip_class):
        raise ValueError("TIP_CLASS must be a non-empty, printable line.")

    if len(template) < 16 or template[:6] != b"PLL\x02\x10\x00":
        raise ValueError("Expected a P-touch Editor Lite PLL template.")
    property_end = 16 + struct.unpack_from("<I", template, 6)[0]
    if template[16:18] != b"\xff\xfe" or template[property_end:property_end + 4] != b"PLI\x00":
        raise ValueError("Unsupported label template structure.")
    properties = template[18:property_end].decode("utf-16-le")
    for field in ("Char", "TextCount", "TextCursor"):
        value = tip_class if field == "Char" else str(len(tip_class.encode("utf-16-le")) // 2)
        properties, count = re.subn(
            rf"(?m)^{field}=[^\r\n]*", lambda _: f"{field}={value}", properties
        )
        if count != 1:
            raise ValueError(f"The template must have exactly one {field} field.")

    image_record = template[property_end:]
    bmp_start = image_record.find(b"\x00\x00BM", 28) + 2
    if bmp_start < 30 or len(image_record) < bmp_start + 66:
        raise ValueError("The template must have one embedded BMP.")
    bmp = image_record[bmp_start:]
    pixel_offset = struct.unpack_from("<I", bmp, 10)[0]
    width, height, planes, depth, compression = struct.unpack_from("<iiHHI", bmp, 18)
    if (
        pixel_offset != 66 or planes != 1 or depth != 32 or compression != 3
        or width <= 0 or height <= 0 or len(bmp) != pixel_offset + width * height * 4
        or struct.unpack_from("<III", bmp, 54) != (0xFF0000, 0xFF00, 0xFF)
    ):
        raise ValueError("Unsupported BMP layout in the label template.")

    quiet_zone = 4
    scale = min(width, height) // (modules.width + 2 * quiet_zone)
    if scale < 2:
        raise ValueError("The QR code is too dense for this template's image block.")
    side = modules.width * scale
    canvas = Image.new("L", (width, height), 255)
    canvas.paste(modules.resize((side, side), Image.Resampling.NEAREST),
                 ((width - side) // 2, (height - side) // 2))
    pixels = canvas.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")

    property_bytes = b"\xff\xfe" + properties.encode("utf-16-le")
    header = bytearray(template[:16])
    struct.pack_into("<I", header, 6, len(property_bytes))
    return bytes(header) + property_bytes + image_record[:bmp_start + pixel_offset] + pixels


def create_label(qr_pdf, tip_class, output, *, template=DEFAULT_TEMPLATE, page=1, crop=None):
    """Write a new .lbt file using a manually supplied QR PDF and TIP_CLASS."""
    return write_label(output, tip_class, read_qr_pdf(qr_pdf, page, crop), template)


def create_openbis_label(perm_id, tip_class, output, *, template=DEFAULT_TEMPLATE):
    """Write a Brother label with a QR code containing the openBIS permId."""
    import qrcode

    qr = qrcode.QRCode(box_size=1, border=0)
    qr.add_data(perm_id)
    modules = qr.make_image().convert("L")
    return write_label(output, tip_class, modules, template)


def write_label(output, tip_class, modules, template):
    template, output = Path(template), Path(output)
    if output.suffix.lower() != ".lbt" or output.resolve() == template.resolve():
        raise ValueError("Choose a new .lbt output path.")
    label = render_label(template.read_bytes(), tip_class, modules)
    with output.open("xb") as file:
        file.write(label)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qr_pdf", type=Path)
    parser.add_argument("tip_class")
    parser.add_argument("output", type=Path)
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--crop", type=float, nargs=4, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    args = parser.parse_args()
    try:
        path = create_label(
            args.qr_pdf, args.tip_class, args.output,
            template=args.template, page=args.page, crop=args.crop,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    print(path)


if __name__ == "__main__":
    main()
