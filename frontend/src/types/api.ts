// Hand-mirrored from app/api/schemas.py — keep in sync with the backend.

export interface SignupRequest {
  email: string;
  password: string;
  display_name: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface UserPublic {
  id: string;
  email: string;
  display_name: string;
  created_at: string;
}

export interface HealthResponse {
  status: "ok";
  app_name: string;
  gemini_model: string;
  has_gemini_api_key: boolean;
  indexed_documents: number;
  demo_mode: boolean;
}

export interface DocumentRecord {
  doc_id: string;
  filename: string;
  extension: string;
  mime_type: string;
  size_bytes: number;
  page_count: number;
  chunk_count: number;
  ingested_at: string;
}

export interface DocumentListResponse {
  documents: DocumentRecord[];
  total_size_bytes: number;
  max_workspace_size_bytes: number;
  max_file_size_bytes: number;
}

export interface IngestionResult {
  doc_id: string;
  filename: string;
  status: "ingested" | "duplicate";
  page_count: number;
  chunk_count: number;
  size_bytes: number;
  latency_ms: number;
}

export interface UploadOutcomeItem {
  filename: string;
  status: "ingested" | "duplicate" | "error";
  result: IngestionResult | null;
  error_message: string | null;
}

export interface BatchUploadResponse {
  items: UploadOutcomeItem[];
}

export interface DeleteResponse {
  deleted: boolean;
}

export interface ConversationSummary {
  conversation_id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationListResponse {
  conversations: ConversationSummary[];
}

export interface VerifiedSource {
  filename: string;
  page_number: number;
  chunk_id: string;
  doc_id: string;
  snippet: string;
  score: number | null;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  sources?: VerifiedSource[];
  standalone_query?: string;
}

export interface ConversationDetailResponse {
  conversation_id: string;
  messages: ChatMessage[];
}

export interface ChatRequest {
  question: string;
  conversation_id: string;
  doc_ids?: string[] | null;
}

export interface ChatDoneEvent {
  answer: string;
  verified_sources: VerifiedSource[];
  standalone_query: string;
  is_refusal: boolean;
  hallucinated_citation_count: number;
}

export interface ErrorResponse {
  detail: string;
}
