import { useRef, useState } from "react";
import { Moon, Sun, Plus, Trash2, FileText, UploadCloud, X } from "lucide-react";
import type {
  BatchUploadResponse,
  ConversationSummary,
  DocumentRecord,
} from "../types/api";

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

interface SidebarProps {
  darkMode: boolean;
  onToggleDark: () => void;
  documents: DocumentRecord[];
  onUpload: (files: File[]) => Promise<BatchUploadResponse>;
  onDeleteDocument: (docId: string) => void;
  docScope: string[] | null;
  onDocScopeChange: (ids: string[] | null) => void;
  conversations: ConversationSummary[];
  activeConversationId: string;
  onNewChat: () => void;
  onSelectConversation: (id: string) => void;
  onDeleteConversation: (id: string) => void;
}

export default function Sidebar({
  darkMode,
  onToggleDark,
  documents,
  onUpload,
  onDeleteDocument,
  docScope,
  onDocScopeChange,
  conversations,
  activeConversationId,
  onNewChat,
  onSelectConversation,
  onDeleteConversation,
}: SidebarProps) {
  const [isDragging, setIsDragging] = useState(false);
  const [uploadErrors, setUploadErrors] = useState<string[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleFiles = async (fileList: FileList | File[]) => {
    const files = Array.from(fileList);
    if (files.length === 0) return;
    setUploadErrors([]);
    const result = await onUpload(files);
    const errors = result.items
      .filter((item) => item.status === "error")
      .map((item) => `${item.filename}: ${item.error_message ?? "upload failed"}`);
    setUploadErrors(errors);
  };

  const toggleDocScope = (docId: string) => {
    if (!docScope) {
      onDocScopeChange([docId]);
      return;
    }
    const next = docScope.includes(docId)
      ? docScope.filter((id) => id !== docId)
      : [...docScope, docId];
    onDocScopeChange(next.length === 0 ? null : next);
  };

  return (
    <aside className="flex h-full w-80 flex-col border-r border-border-light bg-card-light
      dark:border-border-dark dark:bg-card-dark">
      <div className="flex items-center justify-between px-4 py-3">
        <img
          src={darkMode ? "/logo_dark.png" : "/logo_light.png"}
          alt="DocTrace"
          className="h-7"
        />
        <button
          type="button"
          onClick={onToggleDark}
          aria-label="Toggle dark mode"
          className="rounded-full p-2 text-slate-500 hover:bg-slate-100 dark:text-slate-300
            dark:hover:bg-slate-700"
        >
          {darkMode ? <Sun size={18} /> : <Moon size={18} />}
        </button>
      </div>

      <div className="px-4">
        <button
          type="button"
          onClick={onNewChat}
          className="flex w-full items-center justify-center gap-2 rounded-xl border
            border-border-light py-2 text-sm font-medium transition-colors hover:bg-slate-100
            dark:border-border-dark dark:hover:bg-slate-700"
        >
          <Plus size={16} /> New chat
        </button>
      </div>

      <div className="mt-4 px-4">
        <SectionLabel>Sources ({documents.length})</SectionLabel>
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setIsDragging(false);
            void handleFiles(e.dataTransfer.files);
          }}
          onClick={() => fileInputRef.current?.click()}
          className={`flex cursor-pointer flex-col items-center gap-1 rounded-lg border
            border-dashed px-3 py-4 text-center text-xs transition-colors
            ${isDragging ? "border-accent bg-accent/5" : "border-border-light dark:border-border-dark"}`}
        >
          <UploadCloud size={20} className="text-muted-light dark:text-muted-dark" />
          <span className="text-muted-light dark:text-muted-dark">
            Drop .pdf, .docx, .txt, .md or click to upload
          </span>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".pdf,.docx,.txt,.md"
            className="hidden"
            onChange={(e) => {
              if (e.target.files) void handleFiles(e.target.files);
              e.target.value = "";
            }}
          />
        </div>

        {uploadErrors.length > 0 && (
          <div className="mt-2 space-y-1">
            {uploadErrors.map((msg, idx) => (
              <p key={idx} className="text-xs text-red-500">
                {msg}
              </p>
            ))}
          </div>
        )}

        <div className="mt-2 max-h-56 space-y-1.5 overflow-y-auto scrollbar-thin">
          {documents.map((doc) => {
            const checked = !docScope || docScope.includes(doc.doc_id);
            return (
              <div
                key={doc.doc_id}
                className="flex items-center gap-2 rounded-md bg-slate-50 px-2 py-1.5
                  dark:bg-slate-800/60"
              >
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => toggleDocScope(doc.doc_id)}
                  className="accent-indigo-500"
                />
                <FileText size={14} className="shrink-0 text-muted-light dark:text-muted-dark" />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold">{doc.filename}</div>
                  <div className="text-[0.7rem] text-muted-light dark:text-muted-dark">
                    {doc.page_count} page(s) · {formatFileSize(doc.size_bytes)}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => onDeleteDocument(doc.doc_id)}
                  aria-label={`Delete ${doc.filename}`}
                  className="shrink-0 text-muted-light hover:text-red-500 dark:text-muted-dark"
                >
                  <X size={14} />
                </button>
              </div>
            );
          })}
        </div>
        {docScope && (
          <button
            type="button"
            onClick={() => onDocScopeChange(null)}
            className="mt-1 text-xs text-accent hover:underline"
          >
            Clear scope ({docScope.length} selected)
          </button>
        )}
      </div>

      <div className="mt-4 flex-1 overflow-y-auto px-4 pb-4 scrollbar-thin">
        <SectionLabel>Chats</SectionLabel>
        <div className="space-y-1">
          {conversations.map((conv) => (
            <div
              key={conv.conversation_id}
              className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 text-sm
                ${
                  conv.conversation_id === activeConversationId
                    ? "bg-accent/10 text-accent"
                    : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-700"
                }`}
            >
              <button
                type="button"
                onClick={() => onSelectConversation(conv.conversation_id)}
                className="min-w-0 flex-1 truncate text-left"
              >
                {conv.title}
              </button>
              <button
                type="button"
                onClick={() => onDeleteConversation(conv.conversation_id)}
                aria-label="Delete conversation"
                className="shrink-0 text-muted-light opacity-0 hover:text-red-500
                  group-hover:opacity-100 dark:text-muted-dark"
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>
      </div>
    </aside>
  );
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div className="mb-1.5 ml-0.5 text-[0.74rem] font-semibold uppercase tracking-wide
      text-muted-light dark:text-muted-dark">
      {children}
    </div>
  );
}
