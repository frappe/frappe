# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""An animation as one storyboard image of its frames: vision models read only the first
frame of an animated image, and a message takes a limited number of images."""

from __future__ import annotations

from io import BytesIO

from PIL import Image

MAX_FRAMES = 6
COLUMNS = 2
FRAME_SIZE = 1000
GAP = 10


def storyboard(content: bytes, extension: str) -> tuple[bytes, int] | None:
	"""A PNG of up to `MAX_FRAMES` evenly spaced frames, with their count. None for a still image."""
	if extension != "gif":
		return None
	frames = _gif_frames(content)
	if len(frames) < 2:
		return None
	return _tile(frames), len(frames)


def _frame_indexes(total: int) -> list[int]:
	"""Evenly spaced indexes into `total` frames, the first and the last included."""
	count = min(MAX_FRAMES, total)
	if count < 2:
		return list(range(count))
	return [round(i * (total - 1) / (count - 1)) for i in range(count)]


def _gif_frames(content: bytes) -> list[Image.Image]:
	with Image.open(BytesIO(content)) as image:
		frames = []
		for index in _frame_indexes(getattr(image, "n_frames", 1)):
			image.seek(index)
			frames.append(image.convert("RGB"))
		return frames


def _tile(frames: list[Image.Image]) -> bytes:
	"""Frames left to right, top to bottom, each fitted in a `FRAME_SIZE` box."""
	for frame in frames:
		frame.thumbnail((FRAME_SIZE, FRAME_SIZE))
	width = max(frame.width for frame in frames)
	height = max(frame.height for frame in frames)
	rows = -(-len(frames) // COLUMNS)
	sheet = Image.new(
		"RGB", (COLUMNS * width + (COLUMNS - 1) * GAP, rows * height + (rows - 1) * GAP), "black"
	)
	for i, frame in enumerate(frames):
		row, column = divmod(i, COLUMNS)
		sheet.paste(frame, (column * (width + GAP), row * (height + GAP)))
	output = BytesIO()
	sheet.save(output, format="PNG")
	return output.getvalue()
