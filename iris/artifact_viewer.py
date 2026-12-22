from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

from PIL import Image
from rich.style import Style
from rich.text import Text
from textual.events import Resize
from textual.widgets import Static

ASCII_RAMP = " .,:;irs#@"


class ArtifactError(Exception):
    pass


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag in {"title", "h1", "h2", "h3", "p", "li", "br"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"title", "h1", "h2", "h3", "p", "li"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())


class ArtifactViewer(Static):
    def __init__(
        self,
        *,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(id=id, classes=classes)
        self._source: Path | None = None
        self._mode = ""

    def on_resize(self, event: Resize) -> None:
        if self._mode == "image" and self._source is not None:
            self._render_image()

    def show_image(self, path: str | Path) -> None:
        source = Path(path).expanduser().resolve()
        try:
            image = Image.open(source).convert("RGB")
        except OSError as error:
            raise ArtifactError(f"Could not open image: {error}") from error

        self._source = source
        self._mode = "image"
        self._render_image()

    def _render_image(self) -> None:
        if self._source is None:
            return
        try:
            image = Image.open(self._source).convert("RGB")
        except OSError as error:
            raise ArtifactError(f"Could not open image: {error}") from error

        width = max(16, self.size.width)
        height = min(24, max(10, self.size.height))
        image.thumbnail((width, height * 2), Image.Resampling.LANCZOS)
        output = Text()
        for row in range(0, image.height - 1, 2):
            for column in range(image.width):
                top = image.getpixel((column, row))
                bottom = image.getpixel((column, row + 1))
                average = (
                    (top[0] + bottom[0]) // 2,
                    (top[1] + bottom[1]) // 2,
                    (top[2] + bottom[2]) // 2,
                )
                luminance = (
                    average[0] * 299
                    + average[1] * 587
                    + average[2] * 114
                ) // 1000
                char = ASCII_RAMP[
                    min(
                        len(ASCII_RAMP) - 1,
                        luminance * (len(ASCII_RAMP) - 1) // 255,
                    )
                ]
                output.append(
                    char,
                    style=Style(
                        color=(
                            f"#{average[0]:02x}"
                            f"{average[1]:02x}"
                            f"{average[2]:02x}"
                        ),
                    ),
                )
            output.append("\n")
        self.update(output)

    def show_website(self, path: str | Path) -> None:
        source = Path(path).expanduser().resolve()
        try:
            html = source.read_text(encoding="utf-8")
        except OSError as error:
            raise ArtifactError(f"Could not open website: {error}") from error

        parser = _HTMLTextExtractor()
        parser.feed(html)
        visible_text = " ".join(parser.parts)
        visible_text = " ".join(visible_text.split())
        if not visible_text:
            visible_text = "This page has no visible text."
        self.update(
            Text("website preview\n", style="bold #78e8ff")
            + Text(visible_text, style="#d8ecff")
        )
        self._mode = "website"

    def show_error(self, message: str) -> None:
        self.update(Text(message, style="bold #ff6b6b"))
        self._mode = "error"
