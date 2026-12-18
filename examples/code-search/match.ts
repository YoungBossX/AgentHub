export function findLines(files: Record<string, string>, query: string) {
  if (!query) return [];
  return Object.entries(files).flatMap(([path, source]) =>
    source.split("\n").flatMap((line, index) => {
      const start = line.indexOf(query);
      if (start < 0) return [];
      return [{ path, line, number: index + 1, start }];
    })
  );
}
