export function availableActions(role: string, pending: boolean, remaining: number) {
  return {
    apply: role === "support" && !pending && remaining > 0,
    review: role === "review" && pending,
  };
}
