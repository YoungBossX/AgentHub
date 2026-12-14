import { nativeImage } from "electron";
import { fileURLToPath } from "node:url";

export function createWindowIcon() {
  const source = nativeImage.createFromPath(fileURLToPath(
    new URL("../web/public/brand/agenthub.png", import.meta.url),
  ));
  if (source.isEmpty()) return source;

  // Frame the colored tile inside the original artwork, then clear its corners.
  const size = 944;
  const radius = 230;
  const pixels = source.crop({ x: 155, y: 131, width: size, height: size }).toBitmap();
  for (let y = 0; y < size; y += 1) {
    const cornerY = Math.max(0, radius - y - 0.5, y + 0.5 - (size - radius));
    for (let x = 0; x < size; x += 1) {
      const cornerX = Math.max(0, radius - x - 0.5, x + 0.5 - (size - radius));
      const coverage = Math.min(1, Math.max(0, radius + 0.5 - Math.hypot(cornerX, cornerY)));
      if (coverage === 1) continue;

      // Windows bitmaps use premultiplied BGRA.
      const offset = (y * size + x) * 4;
      for (let channel = 0; channel < 4; channel += 1) {
        pixels[offset + channel] = Math.round(pixels[offset + channel] * coverage);
      }
    }
  }
  return nativeImage.createFromBitmap(pixels, { width: size, height: size })
    .resize({ width: 256, height: 256, quality: "best" });
}
