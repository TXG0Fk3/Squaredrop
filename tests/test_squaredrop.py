import base64
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import squaredrop


class TestSquaredropHelpers(unittest.TestCase):
    def test_human_size(self) -> None:
        self.assertEqual(squaredrop.human_size(0), "0 B")
        self.assertEqual(squaredrop.human_size(512), "512 B")
        self.assertEqual(squaredrop.human_size(1536), "1.5 KiB")
        self.assertEqual(squaredrop.human_size(2 * 1024 * 1024), "2.0 MiB")

    def test_path_kind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(squaredrop.path_kind(tmp), "dir")
            self.assertEqual(squaredrop.path_kind(f"{tmp}/photo.png"), "image")
            self.assertEqual(squaredrop.path_kind(f"{tmp}/clip.mp4"), "video")
            self.assertEqual(squaredrop.path_kind(f"{tmp}/bundle.tar.zst"), "archive")
            self.assertEqual(squaredrop.path_kind(f"{tmp}/notes.txt"), "file")

    def test_file_uri(self) -> None:
        self.assertEqual(squaredrop.file_uri("/tmp/my file.png"), "file:///tmp/my%20file.png")

    def test_extract_html_img_src(self) -> None:
        snippet = '<div class="x"><img alt="a" src="https://example.com/a.png?w=10&amp;h=20"></div>'
        self.assertEqual(squaredrop.extract_html_img_src(snippet), "https://example.com/a.png?w=10&h=20")
        self.assertIsNone(squaredrop.extract_html_img_src("<p>no image</p>"))

    def test_decode_moz_url(self) -> None:
        raw = "https://example.com/pic.webp\nTitle".encode("utf-16-le")
        self.assertEqual(squaredrop.decode_moz_url(raw), "https://example.com/pic.webp")

    def test_decode_data_image_uri(self) -> None:
        payload = base64.b64encode(b"fake-png-bytes").decode("ascii")
        res = squaredrop.decode_data_image_uri(f"data:image/jpeg;base64,{payload}")
        self.assertEqual(res, ("jpg", b"fake-png-bytes"))
        self.assertIsNone(squaredrop.decode_data_image_uri("https://example.com/a.png"))

    def test_parse_local_refs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "hello world.txt"
            f1.write_text("hi", encoding="utf-8")
            raw = f"# comment\nfile://{str(f1).replace(' ', '%20')}\n/nonexistent/nope\n{tmp}\n"
            self.assertEqual(squaredrop.parse_local_refs(raw), [str(f1), tmp])


if __name__ == "__main__":
    unittest.main()
