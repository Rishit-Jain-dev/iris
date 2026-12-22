from __future__ import annotations

import math
import time
from dataclasses import dataclass

from rich.style import Style
from rich.text import Text
from textual.widgets import Static


RGB = tuple[int, int, int]
Matrix = tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]


@dataclass(frozen=True)
class Palette:
    deep: RGB
    mid: RGB
    bright: RGB


PALETTE_IDLE = Palette((13, 36, 92), (0, 181, 255), (220, 250, 255))
PALETTE_THINKING = Palette((122, 43, 9), (255, 149, 33), (255, 240, 169))
PALETTE_RESPONDING = Palette((54, 12, 98), (182, 67, 255), (255, 211, 255))

CHAR_RAMP = " .,:;*o#@"
RING_CHARS = " ·•◦○⊙✦"


def _mix(a: RGB, b: RGB, amount: float) -> RGB:
    amount = max(0.0, min(1.0, amount))
    return (
        round(a[0] + (b[0] - a[0]) * amount),
        round(a[1] + (b[1] - a[1]) * amount),
        round(a[2] + (b[2] - a[2]) * amount),
    )


def _gradient(palette: Palette, amount: float) -> RGB:
    amount = max(0.0, min(1.0, amount))
    if amount < 0.5:
        return _mix(palette.deep, palette.mid, amount * 2.0)
    return _mix(palette.mid, palette.bright, (amount - 0.5) * 2.0)


def _hex(color: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)


def _palette_for_color(color: RGB) -> Palette:
    deep = _mix(color, (0, 0, 0), 0.72)
    bright = _mix(color, (255, 255, 255), 0.55)
    return Palette(deep, color, bright)


def _rotation_matrix(
    x_angle: float,
    y_angle: float,
    z_angle: float,
) -> Matrix:
    cos_x, sin_x = math.cos(x_angle), math.sin(x_angle)
    cos_y, sin_y = math.cos(y_angle), math.sin(y_angle)
    cos_z, sin_z = math.cos(z_angle), math.sin(z_angle)
    return (
        (
            cos_y * cos_z,
            -cos_x * sin_z + sin_x * sin_y * cos_z,
            sin_x * sin_z + cos_x * sin_y * cos_z,
        ),
        (
            cos_y * sin_z,
            cos_x * cos_z + sin_x * sin_y * sin_z,
            -sin_x * cos_z + cos_x * sin_y * sin_z,
        ),
        (
            -sin_y,
            sin_x * cos_y,
            cos_x * cos_y,
        ),
    )


def _rotate(
    point: tuple[float, float, float],
    matrix: Matrix,
) -> tuple[float, float, float]:
    x, y, z = point
    return (
        matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z,
        matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z,
        matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z,
    )


class Orb(Static):

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._state = "idle"
        self._target_state = "idle"
        self._palette = PALETTE_IDLE
        self._idle_palette = PALETTE_IDLE
        self._thinking_palette = PALETTE_THINKING
        self._speed = 0.28
        self._pulse_speed = 2.2
        self._angle = 0.0
        self._last_frame = time.monotonic()
        self._sphere_points: list[
            tuple[tuple[float, float, float], tuple[float, float, float]]
        ] = []
        for lat_index in range(42):
            latitude = math.pi * (lat_index + 0.5) / 42.0
            sin_latitude = math.sin(latitude)
            cos_latitude = math.cos(latitude)
            for lon_index in range(74):
                longitude = 2.0 * math.pi * lon_index / 74.0
                normal = (
                    sin_latitude * math.cos(longitude),
                    cos_latitude,
                    sin_latitude * math.sin(longitude),
                )
                self._sphere_points.append(
                    (normal, (normal[0] * 0.72, normal[1] * 0.72, normal[2] * 0.72))
                )
        self._ring_points = [
            (
                math.cos(2.0 * math.pi * point_index / 240.0) * 1.40,
                math.sin(2.0 * math.pi * point_index / 240.0) * 1.40,
            )
            for point_index in range(240)
        ]
        self._style_cache: dict[RGB, Style] = {}

    def set_state(self, state: str) -> None:
        if state not in {"idle", "thinking", "responding"}:
            raise ValueError(f"Unknown orb state: {state}")
        self._target_state = state

    def set_palette(self, state: str, color: RGB) -> None:
        palette = _palette_for_color(color)
        if state == "idle":
            self._idle_palette = palette
        elif state == "thinking":
            self._thinking_palette = palette
        else:
            raise ValueError(f"Cannot customize orb state: {state}")

    def reset_palettes(self) -> None:
        self._idle_palette = PALETTE_IDLE
        self._thinking_palette = PALETTE_THINKING

    @property
    def state(self) -> str:
        return self._target_state

    def on_mount(self) -> None:
        self.set_interval(1 / 30, self.refresh)

    def _update_motion(self, now: float) -> None:
        delta = max(0.0, min(0.08, now - self._last_frame))
        self._last_frame = now
        easing = 1.0 - math.exp(-delta * 5.0)

        target_palette = {
            "idle": self._idle_palette,
            "thinking": self._thinking_palette,
            "responding": PALETTE_RESPONDING,
        }[self._target_state]
        target_speed = {
            "idle": 0.28,
            "thinking": 1.15,
            "responding": 0.72,
        }[self._target_state]
        target_pulse = {
            "idle": 2.2,
            "thinking": 6.2,
            "responding": 8.6,
        }[self._target_state]

        self._palette = Palette(
            _mix(self._palette.deep, target_palette.deep, easing),
            _mix(self._palette.mid, target_palette.mid, easing),
            _mix(self._palette.bright, target_palette.bright, easing),
        )
        self._speed += (target_speed - self._speed) * easing
        self._pulse_speed += (target_pulse - self._pulse_speed) * easing
        self._angle += delta * self._speed
        self._state = self._target_state

    def render(self) -> Text:
        now = time.monotonic()
        self._update_motion(now)
        width = max(16, self.size.width)
        height = max(8, self.size.height)
        cx, cy = width / 2.0, height / 2.0

        scale = min(width * 0.50, height * 0.90)
        depth = [
            [-999.0] * width
            for _ in range(height)
        ]
        chars = [
            [" "] * width
            for _ in range(height)
        ]
        colors: list[list[RGB | None]] = [
            [None] * width
            for _ in range(height)
        ]

        def put(
            x: float,
            y: float,
            z: float,
            char: str,
            color: RGB,
        ) -> None:
            column = round(cx + x)
            row = round(cy + y)
            if 0 <= column < width and 0 <= row < height:
                if z > depth[row][column]:
                    depth[row][column] = z
                    chars[row][column] = char
                    colors[row][column] = color

        pulse = 1.0 + 0.055 * math.sin(now * self._pulse_speed)
        camera = 4.2
        light = (0.35, -0.45, 0.85)
        core_matrix = _rotation_matrix(
            self._angle * 0.34,
            self._angle * 0.57,
            self._angle * 0.21,
        )

        for normal, point in self._sphere_points:
                rotated = _rotate(
                    (
                        point[0] * pulse,
                        point[1] * pulse,
                        point[2] * pulse,
                    ),
                    core_matrix,
                )
                normal_rotated = _rotate(normal, core_matrix)
                factor = camera / (camera - rotated[2])
                projected_x = rotated[0] * scale * factor
                projected_y = rotated[1] * scale * factor * 0.5
                illumination = max(
                    0.0,
                    normal_rotated[0] * light[0]
                    + normal_rotated[1] * light[1]
                    + normal_rotated[2] * light[2],
                )
                shade = 0.12 + 0.88 * illumination
                ramp_index = min(
                    len(CHAR_RAMP) - 1,
                    int(shade * (len(CHAR_RAMP) - 1)),
                )
                put(
                    projected_x,
                    projected_y,
                    rotated[2] * factor,
                    CHAR_RAMP[ramp_index],
                    _gradient(self._palette, shade),
                )

        ring_specs = (
            (0.62, 0.18, 0.13, 1.18),
            (0.15, 1.05, -0.31, 0.82),
            (1.17, 0.43, 0.72, -0.57),
        )
        for ring_index, (x_angle, y_angle, z_angle, speed) in enumerate(
            ring_specs
        ):
            ring_angle = self._angle * speed + ring_index * 1.7
            ring_matrix = _rotation_matrix(
                x_angle + ring_angle * 0.22,
                y_angle + ring_angle * 0.31,
                z_angle + ring_angle,
            )
            for point_index, (ring_x, ring_y) in enumerate(self._ring_points):
                theta = 2.0 * math.pi * point_index / 240.0
                point = (
                    ring_x,
                    ring_y,
                    0.0,
                )
                rotated = _rotate(point, ring_matrix)
                factor = camera / (camera - rotated[2])
                projected_x = rotated[0] * scale * factor
                projected_y = rotated[1] * scale * factor * 0.5
                depth_value = rotated[2] * factor
                shade = 0.34 + 0.66 * (0.5 + 0.5 * math.sin(theta * 2.0 + ring_angle))
                char_index = min(
                    len(RING_CHARS) - 1,
                    int(shade * (len(RING_CHARS) - 1)),
                )
                put(
                    projected_x,
                    projected_y,
                    depth_value,
                    RING_CHARS[char_index],
                    _gradient(self._palette, shade),
                )

        for spark_index in range(24):
            theta = (
                now * (0.55 + spark_index * 0.012)
                + spark_index * 2.399
            )
            radius = 1.48 + 0.08 * math.sin(theta * 3.0)
            point = (
                math.cos(theta) * radius,
                math.sin(theta) * radius,
                math.sin(theta * 0.7) * 0.35,
            )
            rotated = _rotate(
                point,
                _rotation_matrix(0.43, -0.26, self._angle * 0.15),
            )
            factor = camera / (camera - rotated[2])
            put(
                rotated[0] * scale * factor,
                rotated[1] * scale * factor * 0.5,
                rotated[2] * factor,
                "·",
                _gradient(self._palette, 0.27),
            )

        output = Text()
        for row_index, row in enumerate(chars):
            for column_index, char in enumerate(row):
                color = colors[row_index][column_index]
                if color is None:
                    output.append(char)
                else:
                    style = self._style_cache.get(color)
                    if style is None:
                        style = Style(color=_hex(color))
                        self._style_cache[color] = style
                    output.append(char, style=style)
            if row_index < height - 1:
                output.append("\n")
        return output
