export function parseCents(text: string): number {
  if (!/^\d{1,8}(\.\d{1,2})?$/.test(text)) return 0;
  const [whole, fraction = ""] = text.split(".");
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}

export function money(cents: number): string {
  return "¥" + (cents / 100).toFixed(2);
}
