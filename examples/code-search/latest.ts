export function createGate() {
  let version = 0;
  return function begin() {
    const ticket = ++version;
    return () => ticket === version;
  };
}
