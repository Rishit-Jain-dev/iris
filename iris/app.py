from __future__ import annotations

import json
import time

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.color import Color, ColorParseError
from textual.containers import Container
from textual.widgets import Input

from .artifact_viewer import ArtifactError
from .brain import Brain, BrainError
from .chat import ChatLog
from .github import GitHub, GitHubError
from .orb import Orb


class IrisApp(App[None]):
    CSS = """
    Screen {
        background: #02040c;
        color: #d8ecff;
    }

    #stage {
        layout: horizontal;
    }

    #stage.bottom {
        layout: vertical;
    }

    #orb {
        layer: orb;
        width: 100%;
        height: 100%;
    }

    #stage.side-left #orb-panel,
    #stage.side-right #orb-panel {
        width: 68%;
        height: 100%;
    }

    #stage.side-left #side-panel,
    #stage.side-right #side-panel {
        width: 32%;
        height: 100%;
        padding: 1 2;
        layout: vertical;
    }

    #stage.bottom #orb-panel {
        width: 100%;
        height: 68%;
    }

    #stage.bottom #side-panel {
        width: 100%;
        height: 32%;
        padding: 1 2;
        layout: horizontal;
    }

    #stage.bottom #chat {
        width: 1fr;
        height: 100%;
    }

    #stage.bottom #prompt {
        dock: none;
        width: 34%;
        height: 3;
        margin: 0 0 0 2;
    }

    #chat {
        width: 100%;
        height: 1fr;
        margin: 0;
        background: transparent;
        border: round #31546b;
    }

    ArtifactViewer.artifact {
        width: 100%;
        height: auto;
        max-height: 24;
        margin: 1 0;
        background: transparent;
    }

    CodeBlock {
        height: auto;
        margin: 1 0;
        background: transparent;
        border: round #31546b;
    }

    #code-content {
        height: auto;
        margin: 0;
        padding: 0 1 1 1;
        background: transparent;
        border: none;
    }

    #prompt {
        width: 100%;
        height: 3;
        margin: 1 0 0 0;
        background: transparent;
        border: round #31546b;
    }
    """

    BINDINGS = [("ctrl+q", "quit", "Quit")]

    def __init__(self) -> None:
        super().__init__()
        self.brain = Brain()
        self.github = GitHub()
        self._response_text: Text | None = None
        self._response_widget = None
        self._layout = "side-right"

    def compose(self) -> ComposeResult:
        yield Container(
            Container(Orb(id="orb"), id="orb-panel"),
            Container(
                ChatLog(id="chat"),
                Input(placeholder="Ask Iris...", id="prompt"),
                id="side-panel",
            ),
            id="stage",
        )

    def on_mount(self) -> None:
        self._set_layout(self._layout)
        self.query_one("#prompt", Input).focus()

    async def show_image(self, path: str) -> None:
        chat = self.query_one("#chat", ChatLog)
        try:
            await chat.add_image(path)
        except ArtifactError as error:
            await chat.add_error(str(error))

    async def show_website(self, path: str) -> None:
        chat = self.query_one("#chat", ChatLog)
        try:
            await chat.add_website(path)
        except ArtifactError as error:
            await chat.add_error(str(error))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        prompt = event.value.strip()
        if not prompt:
            return
        event.input.clear()
        self.route_message(prompt)

    @work(thread=True, exclusive=True, group="routing")
    def route_message(self, prompt: str) -> None:
        try:
            intent = self.brain.interpret_request(prompt)
        except BrainError as error:
            self.call_from_thread(
                self._show_routing_error,
                prompt,
                str(error),
            )
            return
        self.call_from_thread(self._handle_intent, prompt, intent)

    async def _handle_intent(
        self,
        prompt: str,
        intent: dict[str, str],
    ) -> None:
        name = intent["intent"]
        if name == "chat":
            self.send_message(prompt)
            return
        if name == "reset":
            self._reset_defaults()
            await self._record_local_exchange(
                prompt,
                "Reset Iris to defaults.",
            )
            return
        if name == "image_generation":
            await self._record_local_exchange(
                prompt,
                "Generating an image...",
            )
            self.generate_image(intent["prompt"])
            return
        if name == "github":
            self.run_github(prompt, intent)
            return
        if name == "multi":
            actions = json.loads(intent["actions"])
            replies: list[str] = []
            for action in actions:
                reply = self._apply_intent(action)
                if reply is not None:
                    replies.append(reply)
            await self._record_local_exchange(prompt, " ".join(replies))
            return
        if name == "layout":
            layout = intent["layout"]
            self._set_layout(layout)
            await self._record_local_exchange(
                prompt,
                f"Moved the sidebar to {layout}.",
            )
            return
        if name == "orb_color":
            try:
                color = Color.parse(intent["color"])
            except ColorParseError:
                await self._record_local_exchange(
                    prompt,
                    f"Error: invalid orb colour {intent['color']!r}.",
                )
                return
            rgb = (color.r, color.g, color.b)
            state = intent["state"]
            orb = self.query_one("#orb", Orb)
            if state == "both":
                orb.set_palette("idle", rgb)
                orb.set_palette("thinking", rgb)
                reply = "Set the standby and thinking orb colours."
            else:
                orb.set_palette(state, rgb)
                reply = f"Set the {state} orb colour."
            await self._record_local_exchange(prompt, reply)
            return
        raise ValueError(f"Unknown intent: {name}")

    @work(thread=True, exclusive=True, group="github")
    def run_github(
        self,
        prompt: str,
        intent: dict[str, str],
    ) -> None:
        try:
            number = intent.get("number")
            result = self.github.execute(
                intent["action"],
                query=intent.get("query", ""),
                repository=intent.get("repository", ""),
                number=int(number) if number is not None else None,
            )
        except GitHubError as error:
            self.call_from_thread(
                self._record_local_exchange,
                prompt,
                f"Error: {error}",
            )
            return
        self.call_from_thread(
            self._record_local_exchange,
            prompt,
            result,
        )

    @work(thread=True, exclusive=True, group="image")
    def generate_image(self, prompt: str) -> None:
        try:
            path = self.brain.generate_image(prompt)
        except BrainError as error:
            self.call_from_thread(
                self._record_local_exchange,
                prompt,
                f"Error: {error}",
            )
            return
        self.call_from_thread(self.show_image, str(path))

    def _apply_intent(self, intent: dict[str, str]) -> str | None:
        name = intent["intent"]
        if name == "layout":
            layout = intent["layout"]
            self._set_layout(layout)
            return f"Moved the sidebar to {layout}."
        if name == "orb_color":
            try:
                color = Color.parse(intent["color"])
            except ColorParseError:
                return f"Error: invalid orb colour {intent['color']!r}."
            rgb = (color.r, color.g, color.b)
            state = intent["state"]
            orb = self.query_one("#orb", Orb)
            if state == "both":
                orb.set_palette("idle", rgb)
                orb.set_palette("thinking", rgb)
                return "Set the standby and thinking orb colours."
            orb.set_palette(state, rgb)
            return f"Set the {state} orb colour."
        return None

    async def _show_routing_error(self, prompt: str, message: str) -> None:
        await self._record_local_exchange(
            prompt,
            f"Error: {message}",
        )

    def _reset_defaults(self) -> None:
        self.query_one("#orb", Orb).reset_palettes()
        self._set_layout("side-right")

    async def _record_local_exchange(
        self,
        prompt: str,
        reply: str,
    ) -> None:
        chat = self.query_one("#chat", ChatLog)
        await chat.add_message(
            Text("you: ", style="bold #78e8ff") + Text(prompt)
        )
        await chat.add_message(
            Text("iris: ", style="bold #d28cff") + Text(reply)
        )
        self.brain.remember_exchange(prompt, reply)
        self.query_one("#prompt", Input).focus()

    def _set_layout(self, layout: str) -> None:
        stage = self.query_one("#stage", Container)
        orb_panel = self.query_one("#orb-panel", Container)
        side_panel = self.query_one("#side-panel", Container)

        if layout == "bottom":
            stage.set_classes("bottom")
            stage.move_child(orb_panel, before=side_panel)
        elif layout == "bottom-left":
            stage.set_classes("bottom bottom-left")
            stage.move_child(orb_panel, before=side_panel)
            side_panel.move_child(
                self.query_one("#chat", ChatLog),
                before=self.query_one("#prompt", Input),
            )
        elif layout == "bottom-right":
            stage.set_classes("bottom bottom-right")
            stage.move_child(orb_panel, before=side_panel)
            side_panel.move_child(
                self.query_one("#prompt", Input),
                before=self.query_one("#chat", ChatLog),
            )
        elif layout == "side-left":
            stage.set_classes("side-left")
            stage.move_child(side_panel, before=orb_panel)
        elif layout == "side-right":
            stage.set_classes("side-right")
            stage.move_child(orb_panel, before=side_panel)
        else:
            raise ValueError(f"Unknown layout: {layout}")

        self._layout = layout
        stage.refresh(layout=True)

    @work(thread=True, exclusive=True, group="chat")
    def send_message(self, prompt: str) -> None:
        self.call_from_thread(self._start_response, prompt)
        pending: list[str] = []
        last_flush = time.monotonic()
        try:
            for token in self.brain.stream_reply(prompt):
                pending.append(token)
                now = time.monotonic()
                if now - last_flush >= 1 / 30:
                    self.call_from_thread(
                        self._append_response,
                        "".join(pending),
                    )
                    pending.clear()
                    last_flush = now
        except BrainError as error:
            self.call_from_thread(self._show_error, str(error))
        finally:
            if pending:
                self.call_from_thread(
                    self._append_response,
                    "".join(pending),
                )
            self.call_from_thread(self._finish_response)

    async def _start_response(self, prompt: str) -> None:
        chat = self.query_one("#chat", ChatLog)
        await chat.add_message(
            Text("you: ", style="bold #78e8ff") + Text(prompt)
        )
        response = Text("iris: ", style="bold #d28cff")
        self._response_text = response
        self._response_widget = await chat.add_markdown("")
        self.query_one("#orb", Orb).set_state("thinking")

    def _append_response(self, token: str) -> None:
        if self._response_text is None:
            return
        self._response_text.append(token, style="#e8dfff")
        chat = self.query_one("#chat", ChatLog)
        chat.update_markdown(
            self._response_widget,
            self._response_text.plain.removeprefix("iris: "),
        )

        orb = self.query_one("#orb", Orb)
        if orb.state != "responding":
            orb.set_state("responding")

    def _show_error(self, message: str) -> None:
        if self._response_text is None:
            return
        self._response_text.append(
            f"Error: {message}", style="bold #ff6b6b"
        )
        chat = self.query_one("#chat", ChatLog)
        chat.update_markdown(
            self._response_widget,
            self._response_text.plain.removeprefix("iris: "),
        )

    async def _finish_response(self) -> None:
        chat = self.query_one("#chat", ChatLog)
        await chat.replace_response(
            self._response_widget,
            self._response_text,
        )
        self._response_text = None
        self._response_widget = None
        self.query_one("#orb", Orb).set_state("idle")
        self.query_one("#prompt", Input).focus()
