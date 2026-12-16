import type {
  BatchUploadResponse,
  ChatDoneEvent,
  ChatRequest,
  ConversationDetailResponse,
  ConversationListResponse,
  DeleteResponse,
  DocumentListResponse,
  ErrorResponse,
  HealthResponse,
  LoginRequest,
  SignupRequest,
  UserPublic,
} from "../types/api";
import { parseSSEStream } from "./sse";

/** Fired when the server no longer recognizes our session, e.g. after the demo resets. */
export const SESSION_EXPIRED_EVENT = "doctrace:session-expired";

function reportIfSessionExpired(response: Response): void {
  if (response.status === 401) window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
}

async function asJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    reportIfSessionExpired(response);
    let detail = `Request failed with status ${response.status}`;
    try {
      const body = (await response.json()) as ErrorResponse;
      if (body.detail) detail = body.detail;
    } catch {
      // response body wasn't JSON — keep the generic message
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export function getHealth(): Promise<HealthResponse> {
  return fetch("/api/health", { credentials: "include" }).then((r) => asJson<HealthResponse>(r));
}

export function signup(payload: SignupRequest): Promise<UserPublic> {
  return fetch("/api/auth/signup", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).then((r) => asJson<UserPublic>(r));
}

export function continueAsGuest(): Promise<UserPublic> {
  return fetch("/api/auth/guest", { method: "POST", credentials: "include" }).then((r) =>
    asJson<UserPublic>(r)
  );
}

/** Fetches the bundled sample so it can go through the normal upload path. */
export async function fetchSampleDocument(): Promise<File> {
  const response = await fetch("/sample-handbook.txt");
  if (!response.ok) throw new Error("Could not load the sample document.");
  return new File([await response.blob()], "sample-handbook.txt", { type: "text/plain" });
}

export function login(payload: LoginRequest): Promise<UserPublic> {
  return fetch("/api/auth/login", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).then((r) => asJson<UserPublic>(r));
}

export function logout(): Promise<DeleteResponse> {
  return fetch("/api/auth/logout", { method: "POST", credentials: "include" }).then((r) =>
    asJson<DeleteResponse>(r)
  );
}

export function getCurrentUser(): Promise<UserPublic> {
  return fetch("/api/auth/me", { credentials: "include" }).then((r) => asJson<UserPublic>(r));
}

export function listDocuments(): Promise<DocumentListResponse> {
  return fetch("/api/documents", { credentials: "include" }).then((r) =>
    asJson<DocumentListResponse>(r)
  );
}

export function uploadDocuments(files: File[]): Promise<BatchUploadResponse> {
  const form = new FormData();
  for (const file of files) form.append("files", file);
  return fetch("/api/documents", {
    method: "POST",
    credentials: "include",
    body: form,
  }).then((r) => asJson<BatchUploadResponse>(r));
}

export function deleteDocument(docId: string): Promise<DeleteResponse> {
  return fetch(`/api/documents/${encodeURIComponent(docId)}`, {
    method: "DELETE",
    credentials: "include",
  }).then((r) => asJson<DeleteResponse>(r));
}

export function clearWorkspace(): Promise<DeleteResponse> {
  return fetch("/api/documents", { method: "DELETE", credentials: "include" }).then((r) =>
    asJson<DeleteResponse>(r)
  );
}

export function listConversations(): Promise<ConversationListResponse> {
  return fetch("/api/conversations", { credentials: "include" }).then((r) =>
    asJson<ConversationListResponse>(r)
  );
}

export function getConversation(conversationId: string): Promise<ConversationDetailResponse> {
  return fetch(`/api/conversations/${encodeURIComponent(conversationId)}`, {
    credentials: "include",
  }).then((r) => asJson<ConversationDetailResponse>(r));
}

export function deleteConversation(conversationId: string): Promise<DeleteResponse> {
  return fetch(`/api/conversations/${encodeURIComponent(conversationId)}`, {
    method: "DELETE",
    credentials: "include",
  }).then((r) => asJson<DeleteResponse>(r));
}

export type ChatStreamEvent =
  | { event: "delta"; data: { text: string } }
  | { event: "done"; data: ChatDoneEvent }
  | { event: "error"; data: { message: string } };

export async function* streamChat(
  payload: ChatRequest,
  signal?: AbortSignal
): AsyncGenerator<ChatStreamEvent> {
  const response = await fetch("/api/chat/stream", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) {
    reportIfSessionExpired(response);
    const body = (await response.json().catch(() => null)) as ErrorResponse | null;
    throw new Error(body?.detail ?? `Chat stream failed with status ${response.status}`);
  }
  for await (const evt of parseSSEStream(response)) {
    yield evt as ChatStreamEvent;
  }
}
