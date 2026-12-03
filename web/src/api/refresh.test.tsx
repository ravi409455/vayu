import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import { useRefresh } from "./hooks";

describe("useRefresh", () => {
  it("reads again after a save even while the first load is on its way", async () => {
    const answers: ((v: string[]) => void)[] = [];
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { result } = renderHook(
      () => ({ q: useQuery({ queryKey: ["users"], queryFn: () => new Promise<string[]>((r) => answers.push(r)) }), refresh: useRefresh() }),
      { wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider> },
    );
    await waitFor(() => expect(answers).toHaveLength(1));
    act(() => void result.current.refresh(["users"])); // saved while the list was still loading
    await waitFor(() => expect(answers).toHaveLength(2));
    act(() => {
      answers[0]!([]); // read before the save: without the new user
      answers[1]!(["nina"]);
    });
    await waitFor(() => expect(result.current.q.data).toEqual(["nina"]));
    expect(result.current.q.isError).toBe(false);
  });
});
