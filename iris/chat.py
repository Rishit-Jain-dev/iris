from __future__ import annotations

import re

from rich.markdown import Markdown
from rich.console import JustifyMethod
from rich.syntax import Syntax
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Container, ScrollableContainer
from textual.widgets import Static

from .artifact_viewer import ArtifactViewer


FENCE_PATTERN = re.compile(
    r"```([^\n`]*)\n(.*?)```",
    re.DOTALL,
)


class CodeBlock(Container):
    def __init__(self, code: str, language: str) -> None:
        super().__init__()
        self.code = code
        self.language = language or "code"

    def compose(self) -> ComposeResult:
        yield Static(
            Syntax(
                self.code,
                self.language,
                theme="monokai",
                background_color=None,
                word_wrap=True,
                padding=(0, 1),
            ),
            id="code-content",
        )


class ChatLog(ScrollableContainer):
    async def add_message(self, content: Text) -> Static:
        widget = Static(content)
        await self.mount(widget)
        self.scroll_end(animate=False)
        return widget

    def update_message(self, widget: Static, content: Text) -> None:
        widget.update(content)
        self.scroll_end(animate=False)

    def update_markdown(
        self,
        widget: Static,
        content: str,
        *,
        justify: JustifyMethod | None = None,
    ) -> None:
        widget.update(
            Markdown(
                content,
                code_theme="monokai",
                justify=justify,
                inline_code_lexer="python",
                inline_code_theme="monokai",
            ),
            layout=True,
        )
        self.scroll_end(animate=False)

    async def add_markdown(
        self,
        content: str,
        *,
        justify: JustifyMethod | None = None,
    ) -> Static:
        widget = Static(
            Markdown(
                content,
                code_theme="monokai",
                justify=justify,
                inline_code_lexer="python",
                inline_code_theme="monokai",
            ),
            markup=False,
        )
        await self.mount(widget)
        self.scroll_end(animate=False)
        return widget

    async def add_response_markdown(self, content: str) -> None:
        parts = re.split(
            r"<center>(.*?)</center>",
            content,
            flags=re.DOTALL | re.IGNORECASE,
        )
        for index, part in enumerate(parts):
            if part.strip():
                await self.add_markdown(
                    part,
                    justify="center" if index % 2 else None,
                )

    async def add_image(self, path: str) -> ArtifactViewer:
        viewer = ArtifactViewer(classes="artifact")
        await self.mount(viewer)
        viewer.show_image(path)
        self.scroll_end(animate=False)
        return viewer

    async def add_website(self, path: str) -> ArtifactViewer:
        viewer = ArtifactViewer(classes="artifact")
        await self.mount(viewer)
        viewer.show_website(path)
        self.scroll_end(animate=False)
        return viewer

    async def add_error(self, message: str) -> ArtifactViewer:
        viewer = ArtifactViewer(classes="artifact")
        await self.mount(viewer)
        viewer.show_error(message)
        self.scroll_end(animate=False)
        return viewer

    async def replace_response(
        self,
        widget: Static,
        response: Text,
    ) -> None:
        await widget.remove()
        plain = response.plain
        label = "iris: "
        prefix = label if plain.startswith(label) else ""
        body = plain[len(prefix) :]
        cursor = 0
        label_added = False

        if "```" not in body:
            await self.add_message(
                Text(label, style="bold #d28cff")
            )
            await self.add_response_markdown(body)
            self.scroll_end(animate=False)
            return

        if not label_added:
            await self.add_message(
                Text(label, style="bold #d28cff")
            )
            label_added = True

        for match in FENCE_PATTERN.finditer(body):
            prose = body[cursor : match.start()]
            if prose:
                await self.add_response_markdown(prose)
            language = match.group(1).strip() or "code"
            await self.mount(CodeBlock(match.group(2).rstrip("\n"), language))
            cursor = match.end()

        prose = body[cursor:]
        if prose:
            await self.add_response_markdown(prose)
        elif cursor == 0:
            await self.add_message(
                Text(label, style="bold #d28cff")
            )
            await self.add_response_markdown(body)

        self.scroll_end(animate=False)

