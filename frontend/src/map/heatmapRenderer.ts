import { RISK_COLORS, bandPosition } from "../risk";
import type { HeatmapGrid, HeatmapLayer } from "../types";

/** Longest side of the rendered frame, in pixels. The browser scales it to the map. */
const TARGET_SIZE = 320;
const LUT_STEPS = 256;
const MAX_POSITION = 5;

/**
 * Colour ramp over the 0-5 band scale: each band's colour sits at its centre
 * and blends into its neighbours. Calm weather fades out so the basemap stays
 * readable; anything risky is clearly opaque.
 */
function buildColorTable(): Uint8ClampedArray {
  const rgb = RISK_COLORS.map((hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)));
  const table = new Uint8ClampedArray(LUT_STEPS * 4);
  for (let step = 0; step < LUT_STEPS; step++) {
    const position = (step / (LUT_STEPS - 1)) * MAX_POSITION;
    const centre = Math.min(4, Math.max(0, position - 0.5));
    const lower = Math.floor(centre);
    const upper = Math.min(4, lower + 1);
    const mix = centre - lower;
    // Calm weather is a faint wash; opacity climbs quickly once conditions reach Moderate.
    const alpha =
      position < 0.5 ? 0.1 * (position / 0.5) : 0.1 + 0.52 * Math.min(1, position - 0.5);
    for (let channel = 0; channel < 3; channel++) {
      table[step * 4 + channel] = rgb[lower][channel] * (1 - mix) + rgb[upper][channel] * mix;
    }
    table[step * 4 + 3] = alpha * 255;
  }
  return table;
}

const COLOR_TABLE = buildColorTable();

/**
 * Draws heatmap frames for one grid.
 *
 * The grid is coarse (a cell is several miles wide), so every output pixel is
 * bilinearly interpolated from the four nearest data cells. The interpolation
 * weights depend only on the grid, so they are computed once; drawing a frame
 * is then a single pass over the pixels, fast enough to scrub the time slider.
 */
export class HeatmapRenderer {
  readonly width: number;
  readonly height: number;
  private readonly neighbours: Int32Array; // 4 data indices per pixel, -1 = no data
  private readonly weights: Float32Array; // 4 normalised weights per pixel
  private readonly coverage: Float32Array; // 0..1 edge fade per pixel
  private readonly image: ImageData;
  private readonly positions: Float32Array; // per-cell scratch buffer, reused every frame

  constructor(private readonly grid: HeatmapGrid) {
    const { rows, cols, cells } = grid;
    const scale = Math.max(2, Math.round(TARGET_SIZE / Math.max(rows, cols)));
    this.width = cols * scale;
    this.height = rows * scale;

    const dataIndex = new Int32Array(rows * cols).fill(-1);
    cells.forEach((cell, i) => (dataIndex[cell] = i));

    const pixels = this.width * this.height;
    this.neighbours = new Int32Array(pixels * 4).fill(-1);
    this.weights = new Float32Array(pixels * 4);
    this.coverage = new Float32Array(pixels);
    this.image = new ImageData(this.width, this.height);
    this.positions = new Float32Array(cells.length);

    for (let py = 0; py < this.height; py++) {
      const gy = (py + 0.5) / scale - 0.5;
      const row0 = Math.floor(gy);
      const fy = gy - row0;
      for (let px = 0; px < this.width; px++) {
        const gx = (px + 0.5) / scale - 0.5;
        const col0 = Math.floor(gx);
        const fx = gx - col0;
        const pixel = py * this.width + px;
        let total = 0;
        for (let corner = 0; corner < 4; corner++) {
          const row = row0 + (corner >> 1);
          const col = col0 + (corner & 1);
          if (row < 0 || row >= rows || col < 0 || col >= cols) continue;
          const index = dataIndex[row * cols + col];
          if (index < 0) continue;
          const weight = (corner >> 1 ? fy : 1 - fy) * (corner & 1 ? fx : 1 - fx);
          this.neighbours[pixel * 4 + corner] = index;
          this.weights[pixel * 4 + corner] = weight;
          total += weight;
        }
        if (total > 0) {
          for (let corner = 0; corner < 4; corner++) this.weights[pixel * 4 + corner] /= total;
        }
        // Smoothstep so the corridor edge fades out instead of ending in a hard line.
        this.coverage[pixel] = total * total * (3 - 2 * total);
      }
    }
  }

  draw(canvas: HTMLCanvasElement, layer: HeatmapLayer, hour: number): void {
    if (canvas.width !== this.width || canvas.height !== this.height) {
      canvas.width = this.width;
      canvas.height = this.height;
    }
    const frame = this.grid.layers[layer][hour];
    const positions = this.positions;
    for (let i = 0; i < frame.length; i++) positions[i] = bandPosition(layer, frame[i]);

    const out = this.image.data;
    const { neighbours, weights, coverage } = this;
    for (let pixel = 0; pixel < coverage.length; pixel++) {
      const base = pixel * 4;
      if (coverage[pixel] === 0) {
        out[base + 3] = 0;
        continue;
      }
      let position = 0;
      for (let corner = 0; corner < 4; corner++) {
        const index = neighbours[base + corner];
        if (index >= 0) position += weights[base + corner] * positions[index];
      }
      const entry = Math.min(LUT_STEPS - 1, Math.round((position / MAX_POSITION) * (LUT_STEPS - 1))) * 4;
      out[base] = COLOR_TABLE[entry];
      out[base + 1] = COLOR_TABLE[entry + 1];
      out[base + 2] = COLOR_TABLE[entry + 2];
      out[base + 3] = COLOR_TABLE[entry + 3] * coverage[pixel];
    }
    canvas.getContext("2d")?.putImageData(this.image, 0, 0);
  }
}
