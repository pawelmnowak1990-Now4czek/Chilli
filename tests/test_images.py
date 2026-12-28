"""Step 4: shrinking a screenshot to a WebP copy."""

from pathlib import Path

from PIL import Image

from app import images, storage

HEIC_PHOTO = Path(__file__).parent / "fixtures" / "photo.heic"


def test_duzy_zrzut_zmniejszony_do_webp(tmp_path: Path) -> None:
    source = tmp_path / "zrzut.png"
    Image.new("RGBA", (1290, 2796), (255, 0, 0, 255)).save(source)  # size of an iPhone screenshot

    target = images.shrink_to_webp(source, tmp_path / "kopia.webp")

    with Image.open(target) as result:
        assert result.format == "WEBP"
        assert max(result.size) == 1568
        assert abs(result.size[0] / result.size[1] - 1290 / 2796) < 0.01  # proportions kept


def test_maly_obraz_nie_jest_powiekszany(tmp_path: Path) -> None:
    source = tmp_path / "maly.png"
    Image.new("P", (300, 200)).save(source)  # palette mode, which WebP does not accept directly

    target = images.shrink_to_webp(source, tmp_path / "maly.webp")

    with Image.open(target) as result:
        assert result.size == (300, 200)


def test_a_photo_is_turned_upright(tmp_path: Path) -> None:
    """Phones store photos sideways with a "rotate me" note (EXIF orientation); WebP copies lose the note."""
    photo = Image.new("RGB", (100, 50))
    exif = photo.getexif()
    exif[0x0112] = 6  # orientation: turn 90 degrees clockwise
    photo.save(tmp_path / "photo.jpg", exif=exif)
    target = images.shrink_to_webp(tmp_path / "photo.jpg", tmp_path / "copy.webp")
    with Image.open(target) as copy:
        assert copy.size == (50, 100)


def test_an_iphone_photo_in_heic_is_read_and_upright(tmp_path: Path) -> None:
    """tests/fixtures/photo.heic: 100x50 stored, with a "turn 90 degrees" note, like a portrait photo;
    the left half (the top after turning) is red, the right half blue."""
    target = images.shrink_to_webp(HEIC_PHOTO, tmp_path / "copy.webp")
    with Image.open(target) as copy:
        assert copy.size == (50, 100)
        top, bottom = copy.getpixel((25, 20)), copy.getpixel((25, 80))
    assert top[0] > 200 > 80 > top[2]
    assert bottom[2] > 200 > 80 > bottom[0]


def test_heic_is_recognised_by_its_bytes() -> None:
    """Shortcuts sometimes send a photo as application/octet-stream."""
    assert storage.detect_image_type("application/octet-stream", HEIC_PHOTO.read_bytes()) == "image/heic"
    assert storage.detect_image_type("application/octet-stream", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 20) is None  # a video
