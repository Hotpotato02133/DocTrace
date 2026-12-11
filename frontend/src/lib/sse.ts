// Parses a fetch() Response body stream into Server-Sent Events. Used instead of
// the browser's EventSource API because EventSource only supports GET requests,
// and /api/chat/stream is a POST with a JSON body.

export interface SSEEvent<T = unknown> {
  event: string;
  data: T;
}

export async function* parseSSEStream<T = unknown>(
  response: Response
): AsyncGenerator<SSEEvent<T>> {
  if (!response.body) {
    throw new Error("Response has no readable body");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let separatorIndex: number;
      while ((separatorIndex = buffer.indexOf("\n\n")) !== -1) {
        const block = buffer.slice(0, separatorIndex);
        buffer = buffer.slice(separatorIndex + 2);
        const parsed = parseBlock<T>(block);
        if (parsed) yield parsed;
      }
    }
    if (buffer.trim()) {
      const parsed = parseBlock<T>(buffer);
      if (parsed) yield parsed;
    }
  } finally {
    reader.releaseLock();
  }
}

function parseBlock<T>(block: string): SSEEvent<T> | null {
  let eventName = "message";
  let dataRaw = "";
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) {
      eventName = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      dataRaw = line.slice("data:".length).trim();
    }
  }
  if (!dataRaw) return null;
  try {
    return { event: eventName, data: JSON.parse(dataRaw) as T };
  } catch {
    return null;
  }
}
