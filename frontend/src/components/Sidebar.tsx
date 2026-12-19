import { useRef, useState } from "react";
import {
  FileText,
  Loader2,
  LogOut,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Sun,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import type {
  BatchUploadResponse,
  ConversationSummary,
  DocumentRecord,
  UserPublic,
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
  collapsed: boolean;
  onToggleCollapsed: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  user: UserPublic;
  onLogout: () => void;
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
  collapsed,
  onToggleCollapsed,
  mobileOpen,
  onCloseMobile,
  user,
  onLogout,
}: SidebarProps) {
  const [isDragging, setIsDragging] = useState(false);
  const [uploadErrors, setUploadErrors] = useState<string[]>([]);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [uploadingCount, setUploadingCount] = useState(0);
  const isUploading = uploadingCount > 0;
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleFiles = async (fileList: FileList | File[]) => {
    const files = Array.from(fileList);
    if (files.length === 0 || isUploading) return;
    setUploadErrors([]);
    setUploadNotice(null);
    setUploadingCount(files.length);
    try {
      const { items } = await onUpload(files);
      setUploadErrors(
        items
          .filter((item) => item.status === "error")
          .map((item) => `${item.filename}: ${item.error_message ?? "upload failed"}`)
      );
      const duplicates = items.filter((item) => item.status === "duplicate");
      if (duplicates.length > 0) {
        setUploadNotice(`Already indexed: ${duplicates.map((d) => d.filename).join(", ")}`);
      }
    } catch (err) {
      setUploadErrors([err instanceof Error ? err.message : "Upload failed. Please try again."]);
    } finally {
      setUploadingCount(0);
    }
  };

  const toggleDocScope = (docId: string) => {
    const current = docScope ?? documents.map((doc) => doc.doc_id);
    const next = current.includes(docId)
      ? current.filter((id) => id !== docId)
      : [...current, docId];
    const isEverything = next.length === documents.length;
    onDocScopeChange(next.length === 0 || isEverything ? null : next);
  };

  return (
    <>
      {mobileOpen && (
        <div
          onClick={onCloseMobile}
          aria-hidden="true"
          className="fixed inset-0 z-30 bg-black/50 md:hidden"
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-40 flex h-full w-[85vw] max-w-[300px] flex-col
          border-r border-border bg-surface transition-transform duration-200 ease-out
          md:static md:z-auto md:translate-x-0 md:overflow-hidden
          md:transition-[width] md:duration-150
          ${mobileOpen ? "translate-x-0" : "-translate-x-full"}
          ${collapsed ? "md:w-[54px]" : "md:w-64"}`}
      >
        {collapsed && (
          <CollapsedRail
            darkMode={darkMode}
            onToggleDark={onToggleDark}
            onExpand={onToggleCollapsed}
            onNewChat={onNewChat}
            documentCount={documents.length}
            conversationCount={conversations.length}
            isUploading={isUploading}
            user={user}
            onLogout={onLogout}
          />
        )}

        <div
          className={`h-full min-h-0 flex-col md:min-w-[16rem]
            ${collapsed ? "flex md:hidden" : "flex"}`}
        >
          {/* Top brand bar */}
          <div className="flex h-12 shrink-0 items-center justify-between border-b border-rule px-3">
            <img
              src={darkMode ? "/logo_dark.png" : "/logo_light.png"}
              alt="DocTrace"
              className="h-5"
            />
            <div className="flex items-center gap-0.5">
              <IconButton
                label={darkMode ? "Switch to light mode" : "Switch to dark mode"}
                onClick={onToggleDark}
                icon={darkMode ? <Sun size={15} /> : <Moon size={15} />}
              />
              <IconButton
                label="Collapse sidebar"
                onClick={onToggleCollapsed}
                className="hidden md:inline-flex"
                icon={<PanelLeftClose size={15} />}
              />
              <IconButton
                label="Close menu"
                onClick={onCloseMobile}
                className="md:hidden"
                icon={<X size={16} />}
              />
            </div>
          </div>

          {/* Primary action */}
          <div className="border-b border-rule p-3">
            <button
              type="button"
              onClick={onNewChat}
              className="flex w-full items-center justify-center gap-2 rounded border border-border
                bg-raised px-3 py-2 text-[13px] font-medium text-ink transition-colors
                hover:border-accent/60 hover:bg-ground"
            >
              <Plus size={14} strokeWidth={2} />
              <span>New thread</span>
            </button>
          </div>

          {/* Sources section */}
          <div className="border-b border-rule px-3 py-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[12px] font-medium text-muted">Sources</span>
              <span className="font-mono text-[11px] text-muted tabular-nums">
                {documents.length}
              </span>
            </div>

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
              onClick={() => {
                if (!isUploading) fileInputRef.current?.click();
              }}
              aria-busy={isUploading}
              className={`flex items-center gap-2.5 rounded border border-dashed px-3 py-2.5
                text-[12px] transition-colors
                ${isUploading ? "cursor-progress" : "cursor-pointer"}
                ${
                  isDragging
                    ? "border-accent bg-accent/10 text-ink"
                    : "border-border bg-ground/50 text-muted hover:border-muted hover:text-ink"
                }`}
            >
              {isUploading ? (
                <Loader2 size={15} className="shrink-0 animate-spin text-accent" />
              ) : (
                <Upload size={15} className="shrink-0" />
              )}
              <span className="min-w-0 flex-1 truncate" aria-live="polite">
                {isUploading
                  ? `Indexing ${uploadingCount} file(s)...`
                  : "Upload .pdf, .docx, .txt, .md"}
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

            {uploadNotice && (
              <p className="mt-2 text-[12px] text-muted">{uploadNotice}</p>
            )}
            {uploadErrors.length > 0 && (
              <div className="mt-2 space-y-1">
                {uploadErrors.map((msg, idx) => (
                  <p key={idx} className="text-[12px] text-danger">
                    {msg}
                  </p>
                ))}
              </div>
            )}

            {documents.length > 0 && (
              <div className="scroller mt-2.5 max-h-52 divide-y divide-rule overflow-y-auto">
                {documents.map((doc) => {
                  const checked = !docScope || docScope.includes(doc.doc_id);
                  return (
                    <div
                      key={doc.doc_id}
                      className="group flex items-center gap-2 py-2 transition-colors"
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleDocScope(doc.doc_id)}
                        aria-label={`Include ${doc.filename} in search scope`}
                        className="h-3.5 w-3.5 shrink-0 cursor-pointer rounded-sm"
                      />
                      <FileText size={13} className="shrink-0 text-muted" />
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[12px] font-medium text-ink">
                          {doc.filename}
                        </div>
                        <div className="font-mono text-[11px] text-muted tabular-nums">
                          {doc.page_count}p · {formatFileSize(doc.size_bytes)}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => onDeleteDocument(doc.doc_id)}
                        aria-label={`Delete ${doc.filename}`}
                        className="shrink-0 rounded p-1 text-muted transition-opacity
                          hover:text-danger focus:opacity-100 md:opacity-0 md:group-hover:opacity-100"
                      >
                        <X size={13} />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}

            {docScope && (
              <button
                type="button"
                onClick={() => onDocScopeChange(null)}
                className="mt-2 font-mono text-[11px] text-accent hover:underline"
              >
                Reset scope ({docScope.length}/{documents.length})
              </button>
            )}
          </div>

          {/* Conversations list */}
          <div className="scroller min-h-0 flex-1 overflow-y-auto px-3 py-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[12px] font-medium text-muted">Conversations</span>
              <span className="font-mono text-[11px] text-muted tabular-nums">
                {conversations.length}
              </span>
            </div>

            <div className="space-y-0.5">
              {conversations.map((conv) => {
                const isActive = conv.conversation_id === activeConversationId;
                return (
                  <div
                    key={conv.conversation_id}
                    className={`group flex items-center gap-1 border-l-2 py-1.5 pl-2.5 pr-1.5
                      text-[13px] transition-colors
                      ${
                        isActive
                          ? "border-accent bg-raised font-medium text-ink"
                          : "border-transparent text-muted hover:bg-raised/60 hover:text-ink"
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
                      className="shrink-0 rounded p-1 text-muted transition-opacity
                        hover:text-danger focus:opacity-100 md:opacity-0 md:group-hover:opacity-100"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                );
              })}
              {conversations.length === 0 && (
                <p className="py-1 text-[12px] text-muted">
                  No conversations yet.
                </p>
              )}
            </div>
          </div>

          {/* Account footer */}
          <div className="flex items-center gap-2.5 border-t border-rule px-3 py-2.5">
            <div
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded border
                border-border bg-raised font-mono text-[12px] font-medium text-ink"
            >
              {user.display_name.charAt(0).toUpperCase()}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-[12px] font-medium text-ink">
                {user.display_name}
              </div>
              <div className="truncate font-mono text-[11px] text-muted">
                {user.email}
              </div>
            </div>
            <IconButton label="Log out" onClick={onLogout} icon={<LogOut size={15} />} />
          </div>
        </div>
      </aside>
    </>
  );
}

function IconButton({
  label,
  icon,
  onClick,
  className = "",
}: {
  label: string;
  icon: React.ReactNode;
  onClick: () => void;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className={`inline-flex rounded p-1.5 text-muted transition-colors hover:bg-raised
        hover:text-ink ${className}`}
    >
      {icon}
    </button>
  );
}

function CollapsedRail({
  darkMode,
  onToggleDark,
  onExpand,
  onNewChat,
  documentCount,
  conversationCount,
  isUploading,
  user,
  onLogout,
}: {
  darkMode: boolean;
  onToggleDark: () => void;
  onExpand: () => void;
  onNewChat: () => void;
  documentCount: number;
  conversationCount: number;
  isUploading: boolean;
  user: UserPublic;
  onLogout: () => void;
}) {
  return (
    <nav
      aria-label="Sidebar"
      className="hidden h-full w-[54px] flex-col items-center gap-1 py-2.5 md:flex"
    >
      <IconButton
        label="Expand sidebar"
        onClick={onExpand}
        icon={<PanelLeftOpen size={16} />}
      />
      <button
        type="button"
        onClick={onNewChat}
        aria-label="New thread"
        title="New thread"
        className="mt-1 inline-flex h-8 w-8 items-center justify-center rounded border
          border-border bg-raised text-ink transition-colors hover:border-accent/60"
      >
        <Plus size={15} />
      </button>

      <div className="my-2 h-px w-5 bg-border" />

      <RailButton
        label={isUploading ? "Indexing sources..." : `Sources (${documentCount})`}
        onClick={onExpand}
        count={documentCount}
        icon={
          isUploading ? (
            <Loader2 size={16} className="animate-spin text-accent" />
          ) : (
            <FileText size={16} />
          )
        }
      />
      <RailButton
        label={`Conversations (${conversationCount})`}
        onClick={onExpand}
        count={conversationCount}
        icon={<MessageSquare size={16} />}
      />

      <div className="mt-auto flex flex-col items-center gap-1">
        <IconButton
          label={darkMode ? "Switch to light mode" : "Switch to dark mode"}
          onClick={onToggleDark}
          icon={darkMode ? <Sun size={16} /> : <Moon size={16} />}
        />
        <div className="my-1 h-px w-5 bg-border" />
        <div
          title={`${user.display_name}\n${user.email}`}
          aria-label={`Signed in as ${user.display_name}`}
          className="flex h-7 w-7 items-center justify-center rounded border border-border
            bg-raised font-mono text-[12px] font-medium text-ink"
        >
          {user.display_name.charAt(0).toUpperCase()}
        </div>
        <IconButton label="Log out" onClick={onLogout} icon={<LogOut size={15} />} />
      </div>
    </nav>
  );
}

function RailButton({
  label,
  icon,
  count,
  onClick,
}: {
  label: string;
  icon: React.ReactNode;
  count: number;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className="relative inline-flex h-9 w-9 items-center justify-center rounded text-muted
        transition-colors hover:bg-raised hover:text-ink"
    >
      {icon}
      {count > 0 && (
        <span
          aria-hidden="true"
          className="absolute right-0.5 top-0.5 flex h-3.5 min-w-3.5 items-center justify-center
            rounded-sm bg-accent px-1 font-mono text-[9px] font-semibold leading-none text-white
            tabular-nums"
        >
          {count > 99 ? "99+" : count}
        </span>
      )}
    </button>
  );
}
