from __future__ import annotations

import base64
import json
import os
from collections.abc import Iterator
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError


BASE_URL = "https://ai.hackclub.com/proxy/v1"
MODEL = "qwen/qwen3-32b"
IMAGE_MODEL = "google/gemini-2.5-flash-image"
SYSTEM_PROMPT = (
    "you are iris, a ai agent living in a terminal."
    "keep responses short and accurate."
    "do not use capital letters at the start of sentences. only use them if referring to a specific person or if they are needed in code, or if the user requests a grammatically accurate text"
    "never use emojis or em dashes."
    "when giving code, always put it in fenced markdown code blocks "
    "with a language name."
    "use markdown naturally for emphasis, headings, lists, quotes, "
    "tables, links, and centered text when it improves the answer. "
    "Wrap centered text in <center>...</center>."
    "you may use slang and abbreviations. do not be overly formal or professional unless requested"
)
INTENT_PROMPT = (
    "Decide what the user's latest message asks Iris to do. "
    "Return JSON only. Use one of these intents: "
    "'chat', 'orb_color', 'reset', 'layout', 'image_generation', "
    "'github', or 'multi'. "
    "For orb_color, include state ('idle', 'thinking', or 'both') and "
    "color (a CSS color name or hex). "
    "For layout, include layout ('side-left', 'side-right', 'bottom', "
    "'bottom-left', or 'bottom-right'). "
    "For image_generation, include prompt, a concise image-generation prompt. "
    "For github, include action ('search_repositories', 'list_issues', "
    "'get_issue', 'list_pull_requests', or 'get_pull_request'), query for "
    "search_repositories, repository for repository actions, and number "
    "for get_issue or get_pull_request. "
    "For multi, include actions as a JSON array. Each action must be "
    "an orb_color or layout object. "
    "Use conversation context for follow-up requests. "
    "If the message is ordinary conversation, use chat."
)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


class BrainError(Exception):
    """A user-facing error raised by the AI backend."""


def _suffix_prefix_length(text: str, prefix: str) -> int:
    """Return the longest suffix of text that is a prefix of prefix."""
    limit = min(len(text), len(prefix) - 1)
    for length in range(limit, 0, -1):
        if text.endswith(prefix[:length]):
            return length
    return 0


class ThinkTagFilter:
    """Strip <think>...</think> blocks across streamed chunks."""

    def __init__(self) -> None:
        self._buffer = ""
        self._inside = False

    def feed(self, chunk: str) -> str:
        self._buffer += chunk
        output: list[str] = []

        while self._buffer:
            if self._inside:
                end = self._buffer.find("</think>")
                if end < 0:
                    keep = _suffix_prefix_length(self._buffer, "</think>")
                    if keep:
                        self._buffer = self._buffer[-keep:]
                    else:
                        self._buffer = ""
                    break
                self._buffer = self._buffer[end + len("</think>") :]
                self._inside = False
                continue

            start = self._buffer.find("<think>")
            if start >= 0:
                output.append(self._buffer[:start])
                self._buffer = self._buffer[start + len("<think>") :]
                self._inside = True
                continue

            keep = _suffix_prefix_length(self._buffer, "<think>")
            emit_length = len(self._buffer) - keep
            output.append(self._buffer[:emit_length])
            self._buffer = self._buffer[emit_length:]
            break

        return "".join(output)

    def finish(self) -> str:
        """Flush text left after the final chunk."""
        if self._inside:
            self._buffer = ""
            self._inside = False
            return ""
        text, self._buffer = self._buffer, ""
        return text


class Brain:
    """Owns Iris's conversation history and streaming AI calls."""

    def __init__(self) -> None:
        self.history: list[dict[str, str]] = [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]
        api_key = os.getenv("API_KEY")
        self._client = (
            OpenAI(api_key=api_key, base_url=BASE_URL) if api_key else None
        )

    def remember_exchange(self, user_message: str, assistant_reply: str) -> None:
        self.history.append({"role": "user", "content": user_message})
        self.history.append({"role": "assistant", "content": assistant_reply})

    def interpret_request(self, user_message: str) -> dict[str, str]:
        if self._client is None:
            raise BrainError(
                "API_KEY is missing. Add it to the project-root .env file."
            )

        messages = [
            {"role": "system", "content": INTENT_PROMPT},
            *self.history[1:],
            {"role": "user", "content": user_message},
        ]
        try:
            response = self._client.chat.completions.create(
                model=MODEL,
                messages=messages,
                stream=False,
                temperature=0,
                max_tokens=500,
            )
            content = response.choices[0].message.content
            if content is None:
                return {"intent": "chat"}
            tag_filter = ThinkTagFilter()
            visible = tag_filter.feed(content) + tag_filter.finish()
            start = visible.find("{")
            end = visible.rfind("}")
            if start < 0 or end < start:
                return {"intent": "chat"}
            intent = json.loads(visible[start : end + 1])
        except OpenAIError as error:
            raise BrainError(f"AI request failed: {error}") from error
        except json.JSONDecodeError as error:
            return {"intent": "chat"}

        if not isinstance(intent, dict):
            return {"intent": "chat"}
        name = intent.get("intent")
        if not isinstance(name, str):
            return {"intent": "chat"}
        if name == "chat":
            return {"intent": "chat"}
        if name == "reset":
            return {"intent": "reset"}
        if name == "image_generation":
            prompt = intent.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                return {"intent": "chat"}
            return {"intent": "image_generation", "prompt": prompt.strip()}
        if name == "github":
            action = intent.get("action")
            if not isinstance(action, str) or action not in {
                "search_repositories",
                "list_issues",
                "get_issue",
                "list_pull_requests",
                "get_pull_request",
            }:
                return {"intent": "chat"}
            result: dict[str, str] = {"intent": "github", "action": action}
            query = intent.get("query")
            repository = intent.get("repository")
            number = intent.get("number")
            if isinstance(query, str):
                result["query"] = query
            if isinstance(repository, str):
                result["repository"] = repository
            if isinstance(number, int):
                result["number"] = str(number)
            return result
        if name == "multi":
            actions = intent.get("actions")
            if not isinstance(actions, list):
                return {"intent": "chat"}

            parsed: list[dict[str, str]] = []
            for action in actions:
                if not isinstance(action, dict):
                    return {"intent": "chat"}

                action_name = action.get("intent")
                if action_name == "layout":
                    layout = action.get("layout")
                    if not isinstance(layout, str) or layout not in {
                        "side-left",
                        "side-right",
                        "bottom",
                        "bottom-left",
                        "bottom-right",
                    }:
                        return {"intent": "chat"}
                    parsed.append({"intent": "layout", "layout": layout})
                elif action_name == "orb_color":
                    state = action.get("state")
                    color = action.get("color")
                    if (
                        not isinstance(state, str)
                        or state not in {"idle", "thinking", "both"}
                        or not isinstance(color, str)
                    ):
                        return {"intent": "chat"}
                    parsed.append(
                        {
                            "intent": "orb_color",
                            "state": state,
                            "color": color,
                        }
                    )
                else:
                    return {"intent": "chat"}
            if not parsed:
                return {"intent": "chat"}
            return {"intent": "multi", "actions": json.dumps(parsed)}
        if name == "layout":
            layout = intent.get("layout")
            if not isinstance(layout, str) or layout not in {
                "side-left",
                "side-right",
                "bottom",
                "bottom-left",
                "bottom-right",
            }:
                return {"intent": "chat"}
            return {"intent": "layout", "layout": layout}
        if name == "orb_color":
            state = intent.get("state")
            color = intent.get("color")
            if (
                not isinstance(state, str)
                or state not in {"idle", "thinking", "both"}
                or not isinstance(color, str)
            ):
                return {"intent": "chat"}
            return {"intent": "orb_color", "state": state, "color": color}
        return {"intent": "chat"}

    def generate_image(self, prompt: str) -> Path:
        if self._client is None:
            raise BrainError(
                "API_KEY is missing. Add it to the project-root .env file."
            )

        try:
            response = self._client.images.generate(
                model=IMAGE_MODEL,
                prompt=prompt,
                n=1,
                response_format="b64_json",
            )
        except OpenAIError as error:
            raise BrainError(f"Image request failed: {error}") from error

        image_data = response.data[0].b64_json
        if not image_data:
            raise BrainError("Image API returned no image data.")

        output_dir = PROJECT_ROOT / "generated_images"
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / (
            f"iris-{os.getpid()}-{len(list(output_dir.glob('*.png')))}.png"
        )
        output.write_bytes(base64.b64decode(image_data))
        return output

    def stream_reply(self, user_message: str) -> Iterator[str]:
        """Yield visible response text and retain the conversation."""
        if self._client is None:
            raise BrainError(
                "API_KEY is missing. Add it to the project-root .env file."
            )

        self.history.append({"role": "user", "content": user_message})
        tag_filter = ThinkTagFilter()
        reply_parts: list[str] = []

        try:
            stream = self._client.chat.completions.create(
                model=MODEL,
                messages=self.history,
                stream=True,
            )
            for chunk in stream:
                if not chunk.choices:
                    continue
                content = chunk.choices[0].delta.content
                if not content:
                    continue
                visible = tag_filter.feed(content)
                if visible:
                    reply_parts.append(visible)
                    yield visible

            visible = tag_filter.finish()
            if visible:
                reply_parts.append(visible)
                yield visible
        except OpenAIError as error:
            raise BrainError(f"AI request failed: {error}") from error

        reply = "".join(reply_parts)
        if reply:
            self.history.append({"role": "assistant", "content": reply})
