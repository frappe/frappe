/** The ink a signature is stored in: near-black on a clear background, so it prints like desk's. */
export const SIGNATURE_INK = "#171717";

const LINE_WIDTH = 2;
const MAX_PIXEL_RATIO = 2;
/** Clear space kept around the strokes when the saved image is cropped to them, in CSS pixels. */
const CROP_MARGIN = 4;

interface Point {
  x: number;
  y: number;
}

interface Size {
  width: number;
  height: number;
}

/** What the pad's Save stores: the old value when nothing changed, the drawing when there is ink, else null. */
export function savedSignature(
  surface: { isTouched: boolean; hasInk: boolean } | null,
  original: string | null,
  exportImage: () => string
): string | null {
  if (!surface?.isTouched) return original;
  return surface.hasInk ? exportImage() : null;
}

/** The scale that fits a stored image into the pad without enlarging it; its pixels count as CSS pixels. */
export function fitScale(image: Size, pad: Size): number {
  if (!image.width || !image.height) return 1;
  return Math.min(1, pad.width / image.width, pad.height / image.height);
}

/** The box around every pixel with ink, grown by `margin` and kept inside the image; null when blank. */
export function inkBounds(
  pixels: { data: ArrayLike<number>; width: number; height: number },
  margin: number
): { x: number; y: number; width: number; height: number } | null {
  const { data, width, height } = pixels;
  let left = width;
  let top = height;
  let right = -1;
  let bottom = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (!data[(y * width + x) * 4 + 3]) continue;
      left = Math.min(left, x);
      right = Math.max(right, x);
      top = Math.min(top, y);
      bottom = Math.max(bottom, y);
    }
  }
  if (right < 0) return null;
  const x = Math.max(0, left - margin);
  const y = Math.max(0, top - margin);
  return {
    x,
    y,
    width: Math.min(width, right + margin + 1) - x,
    height: Math.min(height, bottom + margin + 1) - y,
  };
}

/**
 * The scale that keeps every stroke when a pad of `from` CSS pixels becomes `to`: 1 while the strokes still fit,
 * smaller once the pad cuts into them.
 */
export function keptScale(
  pixels: { data: ArrayLike<number>; width: number; height: number },
  from: Size,
  to: Size
): number {
  const ink = inkBounds(pixels, 0);
  if (!ink || !pixels.width || !pixels.height) return 1;
  const extent = {
    width: ((ink.x + ink.width) * from.width) / pixels.width,
    height: ((ink.y + ink.height) * from.height) / pixels.height,
  };
  return fitScale(extent, to);
}

function midpoint(a: Point, b: Point): Point {
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
}

/**
 * Draws a signature on a canvas: smooth strokes (quadratic curves through midpoints), sharp up to
 * twice the device's pixel ratio, kept across a resize. A canvas with no 2D context only tracks state.
 */
export class SignatureSurface {
  hasInk = false;
  /** Whether the person drew or cleared since the pad opened. */
  isTouched = false;
  private readonly context: CanvasRenderingContext2D | null;
  private points: Point[] = [];
  private origin = { left: 0, top: 0 };
  private size: Size = { width: 0, height: 0 };
  private loadCount = 0;
  /** A stored signature that loaded before the canvas had a size. */
  private pending: HTMLImageElement | null = null;

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly onInk: (hasInk: boolean) => void
  ) {
    this.context = canvas.getContext("2d");
  }

  get pixelRatio(): number {
    return Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO);
  }

  /** Matches the canvas to its laid-out size, keeping what is drawn in place, scaled down only if it would be cut. */
  resize() {
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (!width || !height) return;
    if (width === this.size.width && height === this.size.height) return;
    const previous = this.hasInk ? this.snapshot() : null;
    const scale = previous ? this.keptScaleOf(previous, { width, height }) : 1;
    const ratio = this.pixelRatio;
    this.canvas.width = Math.round(width * ratio);
    this.canvas.height = Math.round(height * ratio);
    this.context?.setTransform(ratio, 0, 0, ratio, 0, 0);
    if (previous)
      this.context?.drawImage(
        previous,
        0,
        0,
        this.size.width * scale,
        this.size.height * scale
      );
    this.size = { width, height };
    if (this.pending) this.drawUnder(this.pending);
  }

  /** Draws a stored signature under any strokes made while it loads. */
  load(url: string) {
    const count = ++this.loadCount;
    this.setInk(true);
    const image = new Image();
    image.onload = () => {
      if (count === this.loadCount) this.drawUnder(image);
    };
    image.src = url;
  }

  clear() {
    this.loadCount++;
    this.pending = null;
    this.points = [];
    this.isTouched = true;
    this.context?.clearRect(0, 0, this.size.width, this.size.height);
    this.setInk(false);
  }

  begin(event: { clientX: number; clientY: number }) {
    const rect = this.canvas.getBoundingClientRect();
    this.origin = { left: rect.left, top: rect.top };
    const point = this.pointOf(event);
    this.points = [point];
    this.isTouched = true;
    this.setInk(true);
    this.dot(point);
  }

  extend(event: { clientX: number; clientY: number }) {
    if (!this.points.length) return;
    this.points.push(this.pointOf(event));
    const [a, b, c] = this.points.slice(-3);
    if (!c) return this.line(a, midpoint(a, b));
    this.curve(midpoint(a, b), b, midpoint(b, c));
  }

  end() {
    const [a, b] = this.points.slice(-2);
    if (b) this.line(midpoint(a, b), b);
    this.points = [];
  }

  /** The drawing as a PNG, cropped to the strokes so it fills a preview box or a panel row. */
  toDataURL(): string {
    const { width, height } = this.canvas;
    const pixels = this.context?.getImageData(0, 0, width, height);
    const box = pixels && inkBounds(pixels, Math.round(CROP_MARGIN * this.pixelRatio));
    if (!box) return this.canvas.toDataURL("image/png");
    const cropped = document.createElement("canvas");
    cropped.width = box.width;
    cropped.height = box.height;
    const context = cropped.getContext("2d");
    if (!context) return this.canvas.toDataURL("image/png");
    context.drawImage(this.canvas, box.x, box.y, box.width, box.height, 0, 0, box.width, box.height);
    return cropped.toDataURL("image/png");
  }

  private setInk(hasInk: boolean) {
    this.hasInk = hasInk;
    this.onInk(hasInk);
  }

  private pointOf(event: { clientX: number; clientY: number }): Point {
    return {
      x: event.clientX - this.origin.left,
      y: event.clientY - this.origin.top,
    };
  }

  private keptScaleOf(previous: HTMLCanvasElement, to: Size): number {
    const pixels = previous
      .getContext("2d")
      ?.getImageData(0, 0, previous.width, previous.height);
    return pixels ? keptScale(pixels, this.size, to) : 1;
  }

  private snapshot(): HTMLCanvasElement {
    const copy = document.createElement("canvas");
    copy.width = this.canvas.width;
    copy.height = this.canvas.height;
    copy.getContext("2d")?.drawImage(this.canvas, 0, 0);
    return copy;
  }

  private drawUnder(image: HTMLImageElement) {
    const context = this.context;
    if (!context) return;
    this.pending = this.size.width ? null : image;
    if (this.pending) return;
    const scale = fitScale(
      { width: image.naturalWidth, height: image.naturalHeight },
      this.size
    );
    const height = image.naturalHeight * scale;
    context.save();
    context.globalCompositeOperation = "destination-over";
    const top = (this.size.height - height) / 2;
    context.drawImage(image, 0, top, image.naturalWidth * scale, height);
    context.restore();
  }

  private pen(): CanvasRenderingContext2D | null {
    const context = this.context;
    if (!context) return null;
    context.strokeStyle = SIGNATURE_INK;
    context.fillStyle = SIGNATURE_INK;
    context.lineWidth = LINE_WIDTH;
    context.lineCap = "round";
    context.lineJoin = "round";
    context.beginPath();
    return context;
  }

  private dot(point: Point) {
    const context = this.pen();
    context?.arc(point.x, point.y, LINE_WIDTH / 2, 0, Math.PI * 2);
    context?.fill();
  }

  private line(from: Point, to: Point) {
    const context = this.pen();
    context?.moveTo(from.x, from.y);
    context?.lineTo(to.x, to.y);
    context?.stroke();
  }

  private curve(from: Point, control: Point, to: Point) {
    const context = this.pen();
    context?.moveTo(from.x, from.y);
    context?.quadraticCurveTo(control.x, control.y, to.x, to.y);
    context?.stroke();
  }
}
