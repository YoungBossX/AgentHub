const LAUNCH_ID_HEADER = "x-agenthub-launch-id";

export function webUrl(value) {
  try {
    const url = new URL(value);
    if (["http:", "https:"].includes(url.protocol) && !url.username && !url.password) return url;
  } catch { /* A malformed address is not a navigation target. */ }
}

export function acceptsWorkbenchDocument({ url, responseHeaders }, origin, launchIdentity) {
  if (!launchIdentity || webUrl(url)?.origin !== origin) return false;
  const identities = Object.entries(responseHeaders ?? {}).flatMap(([key, values]) => (
    key.toLowerCase() === LAUNCH_ID_HEADER ? values : []
  ));
  return identities.length === 1 && identities[0] === launchIdentity;
}

export function parseWorkbenchBounds(value) {
  if (!value || typeof value !== "object") return null;
  const { x, y, width, height } = value;
  if (![x, y, width, height].every(Number.isSafeInteger)
    || Math.abs(x) > 100000 || Math.abs(y) > 100000
    || width < 1 || height < 1 || width > 100000 || height > 100000) return null;
  return { x, y, width, height };
}

export function workbenchWindowOptions(workArea, savedBounds) {
  const saved = parseWorkbenchBounds(savedBounds);
  const clamp = (value, minimum, maximum) => Math.min(maximum, Math.max(minimum, value));
  const minWidth = Math.min(420, workArea.width);
  const minHeight = Math.min(360, workArea.height);
  const width = clamp(saved?.width ?? 1440, minWidth, workArea.width);
  const height = clamp(saved?.height ?? 900, minHeight, workArea.height);
  return {
    x: clamp(saved?.x ?? (workArea.x + Math.floor((workArea.width - width) / 2)), workArea.x, workArea.x + workArea.width - width),
    y: clamp(saved?.y ?? (workArea.y + Math.floor((workArea.height - height) / 2)), workArea.y, workArea.y + workArea.height - height),
    width, height, minWidth, minHeight,
  };
}
