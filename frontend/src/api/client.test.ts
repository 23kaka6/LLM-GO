import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, createSseParser, isCommittedMove } from "./client";

describe("api client models", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  it("posts test to /api/models/3/test", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ latency_ms: 12, error: null }), { status: 200 }),
    );

    await api.models.test(3);

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/models/3/test");
    expect(init?.method).toBe("POST");
  });

  it("omits api_key from update JSON when not provided", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ id: 1, name: "renamed" }), { status: 200 }),
    );

    await api.models.update(1, { name: "renamed" });

    const body = fetchMock.mock.calls[0]![1]?.body;
    expect(typeof body).toBe("string");
    const parsed = JSON.parse(body as string) as Record<string, unknown>;
    expect(parsed).toEqual({ name: "renamed" });
    expect("api_key" in parsed).toBe(false);
  });
});

describe("SSE parser", () => {
  it("joins split chunks with multiline data and does not treat api_error as a move", () => {
    const parser = createSseParser();
    const first = parser.push('event: attempt_failed\ndata: {"ply": 4,\n');
    expect(first).toEqual([]);

    const failed = parser.push('data: "error_detail": "坐标重复"}\n\n');
    expect(failed).toEqual([
      {
        event: "attempt_failed",
        data: { ply: 4, error_detail: "坐标重复" },
      },
    ]);
    expect(isCommittedMove(failed[0]!)).toBe(false);

    const apiError = parser.push(
      'event: api_error\ndata: {"message":"超时","retryable":true}\n\n',
    );
    expect(apiError).toEqual([
      {
        event: "api_error",
        data: { message: "超时", retryable: true },
      },
    ]);
    expect(isCommittedMove(apiError[0]!)).toBe(false);
    expect(apiError[0]!.event).not.toBe("move_committed");
  });
});