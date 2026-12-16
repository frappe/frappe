# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""An animation or video as one storyboard image of its frames: vision models read only the
first frame of an animated image, and a message takes a limited number of images."""

from __future__ import annotations

import shutil
import subprocess
from io import BytesIO
from tempfile import NamedTemporaryFile

from PIL import Image

import frappe
from frappe import _

MAX_FRAMES = 6
COLUMNS = 2
FRAME_SIZE = 1000
GAP = 10
# forced, so a file named .mp4 cannot be read as a playlist that opens other files
VIDEO_DEMUXERS = {"mp4": "mov", "mov": "mov", "mkv": "matroska", "webm": "matroska"}
VIDEO_EXTENSIONS = set(VIDEO_DEMUXERS)
FFMPEG_TIMEOUT = 30
# seconds before the end, where a seek finds no frame
END_MARGIN = 0.1


def videos_supported() -> bool:
	"""Whether this server has ffmpeg and ffprobe to read video frames."""
	return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def storyboard(content: bytes, extension: str) -> tuple[bytes, int] | None:
	"""A PNG of up to `MAX_FRAMES` evenly spaced frames, with their count. None for a still image."""
	if extension in VIDEO_EXTENSIONS:
		frames = _video_frames(content, extension)
	elif extension == "gif":
		frames = _gif_frames(content)
	else:
		return None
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


def _video_frames(content: bytes, extension: str) -> list[Image.Image]:
	# a temporary file, as an mp4 is read by seeking
	with NamedTemporaryFile(suffix=f".{extension}") as video:
		video.write(content)
		video.flush()
		source = ["-protocol_whitelist", "file", "-f", VIDEO_DEMUXERS[extension], "-i", video.name]
		end = max(0.0, _duration(source) - END_MARGIN)
		times = [end * i / (MAX_FRAMES - 1) for i in range(MAX_FRAMES)]
		return [_video_frame(source, time) for time in times]


def _duration(source: list[str]) -> float:
	"""From the video's packets: a browser's screen recording has no duration in its header."""
	packets = ["-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0"]
	output = _run(["ffprobe", "-v", "error", *source, *packets])
	times = [float(line) for line in output.decode().split() if line != "N/A"]
	if not times:
		_unreadable()
	return max(times) - min(times)


def _video_frame(source: list[str], time: float) -> Image.Image:
	png_out = ["-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"]
	png = _run(["ffmpeg", "-v", "error", "-ss", f"{time:.3f}", *source, *png_out])
	with Image.open(BytesIO(png)) as frame:
		return frame.convert("RGB")


def _run(command: list[str]) -> bytes:
	try:
		output = subprocess.run(command, capture_output=True, check=True, timeout=FFMPEG_TIMEOUT).stdout
	except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
		_unreadable()
	if not output.strip():
		_unreadable()
	return output


def _unreadable() -> None:
	frappe.throw(_("Could not read the frames of this video."), title=_("Unreadable Video"))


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
