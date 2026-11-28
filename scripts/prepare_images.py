"""Make images/ from the originals: the files the recorder sends and the site shows, byte for byte.

    uv run --with pillow --with cryptography --with c2pa-python==0.39.0 python -m scripts.prepare_images ORIGINALS

ORIGINALS holds the files named in images/sources.json under "original". Each is shrunk to 1280 px on its long side
and saved as a JPEG. Two get more:

- ``lighthouse-stock``: the lighthouse render with a made-up stock-library watermark drawn over it.
- ``lighthouse-signed``: the lighthouse render with a C2PA manifest saying a model made it. It is signed with a
  certificate made here and thrown away, which no trust list knows: the reader should call the manifest ``Valid``
  and list ``signingCredential.untrusted``.

This was run once. The recorder never runs it: a second run draws the same pixels but signs with a new key.
"""

from __future__ import annotations

import datetime
import hashlib
import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent.parent
IMAGES = ROOT / "images"
LONG_SIDE = 1280
QUALITY = 88
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
WATERMARK = "PICTOVAULT"  # no such library: the watermark is ours


def shrink(path: Path) -> Image.Image:
    image = Image.open(path).convert("RGB")
    image.thumbnail((LONG_SIDE, LONG_SIDE), Image.Resampling.LANCZOS)
    return image


def jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=QUALITY, optimize=True)
    return out.getvalue()


def watermarked(image: Image.Image) -> Image.Image:
    """A tiled, half-transparent wordmark on the diagonal, and a solid one in the corner, as stock previews have."""
    font = ImageFont.truetype(FONT, 54)
    layer = Image.new("RGBA", (image.width * 2, image.height * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for row, y in enumerate(range(0, layer.height, 230)):
        for x in range(-300 if row % 2 else 0, layer.width, 600):
            draw.text((x, y), WATERMARK, font=font, fill=(255, 255, 255, 96))
    layer = layer.rotate(28, resample=Image.Resampling.BICUBIC)
    left, top = (layer.width - image.width) // 2, (layer.height - image.height) // 2
    out = Image.alpha_composite(image.convert("RGBA"), layer.crop((left, top, left + image.width, top + image.height)))
    draw = ImageDraw.Draw(out)
    corner = ImageFont.truetype(FONT, 30)
    draw.text(
        (image.width - 24, image.height - 20), f"© {WATERMARK}", font=corner, fill=(255, 255, 255, 235), anchor="rd"
    )
    return out.convert("RGB")


def throwaway_credentials() -> tuple[bytes, bytes]:
    """A certificate chain (leaf, then its CA) and the leaf's key, made for one signature."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = datetime.datetime.now(datetime.UTC)

    def name(common: str) -> x509.Name:
        return x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "argus-retina-demo (test, untrusted)"),
                x509.NameAttribute(NameOID.COMMON_NAME, common),
            ]
        )

    def certificate(subject, issuer, public, signer, *, ca: bool, authority):
        usage = dict.fromkeys(
            (
                "content_commitment",
                "key_encipherment",
                "data_encipherment",
                "key_agreement",
                "encipher_only",
                "decipher_only",
            ),
            False,
        )
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(public)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(digital_signature=not ca, key_cert_sign=ca, crl_sign=ca, **usage), critical=True
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(authority), critical=False)
        )
        if not ca:
            builder = builder.add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=True
            )
        return builder.sign(signer, hashes.SHA256())

    ca_key, leaf_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = name("argus-retina-demo test CA")
    ca = certificate(ca_name, ca_name, ca_key.public_key(), ca_key, ca=True, authority=ca_key.public_key())
    leaf = certificate(
        name("argus-retina-demo test signer"),
        ca_name,
        leaf_key.public_key(),
        ca_key,
        ca=False,
        authority=ca_key.public_key(),
    )
    chain = b"".join(c.public_bytes(serialization.Encoding.PEM) for c in (leaf, ca))
    key = leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return chain, key


def signed(data: bytes, title: str) -> bytes:
    from c2pa import Builder, C2paSignerInfo, C2paSigningAlg, Signer

    manifest = {
        "claim_generator_info": [{"name": "argus-retina-demo", "version": "1"}],
        "title": title,
        "format": "image/jpeg",
        "assertions": [
            {
                "label": "c2pa.actions.v2",
                "data": {
                    "actions": [
                        {
                            "action": "c2pa.created",
                            "digitalSourceType": "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia",
                        }
                    ]
                },
            }
        ],
    }
    chain, key = throwaway_credentials()
    info = C2paSignerInfo(alg=C2paSigningAlg.ES256, sign_cert=chain, private_key=key, ta_url=None)
    out = io.BytesIO()
    with Signer.from_info(info) as signer, Builder(manifest) as builder:
        builder.sign(signer, "image/jpeg", io.BytesIO(data), out)
    return out.getvalue()


def main(originals: Path) -> None:
    sources = json.loads((IMAGES / "sources.json").read_text())
    for entry in sources["images"]:
        image = shrink(originals / entry["original"])
        if entry["id"] == "lighthouse-stock":
            image = watermarked(image)
        data = jpeg(image)
        if entry["id"] == "lighthouse-signed":
            data = signed(data, entry["file"])
        (IMAGES / entry["file"]).write_bytes(data)
        entry.update(width=image.width, height=image.height, sha256=hashlib.sha256(data).hexdigest())
        print(f"{entry['file']}: {image.width}x{image.height}, {len(data)} bytes")
    (IMAGES / "sources.json").write_text(json.dumps(sources, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
