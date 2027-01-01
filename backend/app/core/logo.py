"""A client's logo: kept once under Clients, and put on its payslips and letters."""

import io

from fastapi import HTTPException
from PIL import Image, ImageChops

from app.models import Client
from app.portal import files


def clean(name: str, data: bytes) -> bytes:
    """The picture as a PNG of a sensible size, without the empty edge around it, or why it can't be used."""
    if not name.lower().endswith((".png", ".jpg", ".jpeg")):
        raise HTTPException(400, "Choose the logo as a PNG or JPG picture")
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > 60_000_000:
            raise HTTPException(400, "This picture is too large. Choose a smaller one.")
        im = im.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError) as x:
        raise HTTPException(400, "This picture can't be read. Save it again and retry.") from x
    on_white = Image.new("RGB", im.size, "white")
    on_white.paste(im, mask=im.getchannel("A"))
    edge = ImageChops.difference(on_white, Image.new("RGB", im.size, "white")).convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()
    if edge is None:
        raise HTTPException(400, "This picture is blank or all white, so it would not show on paper. Choose the logo made for a white background.")
    im = im.crop(edge)
    im.thumbnail((900, 500))
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()


def of(c: Client | None) -> bytes | None:
    """None where there is no logo. A letter never fails for the want of one."""
    if c is None or not c.logo_key:
        return None
    try:
        return files.load(c.logo_key)
    except HTTPException:
        return None


def fit(data: bytes, width: float, height: float) -> tuple[float, float]:
    """Its width and height inside this box, in the same unit."""
    w, h = Image.open(io.BytesIO(data)).size
    k = min(width / w, height / h)
    return w * k, h * k
