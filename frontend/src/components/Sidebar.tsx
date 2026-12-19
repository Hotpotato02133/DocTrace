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
  UploadCloud,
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
  /** Desktop-only icon rail. Only applies at `md` and up: the phone drawer
   *  always shows the full panel, whatever this flag says. */
  collapsed: boolean;
  onToggleCollapsed: () => void;
  /** Mobile slide-in drawer visibility; irrelevant at `md` and above, where
   *  the sidebar is always part of the static layout. */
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
        setUploadNotice(`Already uploaded: ${duplicates.map((d) => d.filename).join(", ")}`);
      }
    } catch (err) {
      setUploadErrors([err instanceof Error ? err.message : "Upload failed. Please try again."]);
    } finally {
      setUploadingCount(0);
    }
  };

  const toggleDocScope = (docId: string) => {
    // A null scope means "every document", so start from the full list.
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
          className="fixed inset-0 z-30 bg-slate-900/50 backdrop-blur-[1px] md:hidden"
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-40 flex h-full w-[85vw] max-w-[320px] flex-col
          border-r border-border-light bg-card-light shadow-2xl transition-transform
          duration-300 ease-out dark:border-border-dark dark:bg-card-dark
          md:static md:z-auto md:translate-x-0 md:overflow-hidden md:shadow-none
          md:transition-[width] md:duration-200
          ${mobileOpen ? "translate-x-0" : "-translate-x-full"}
          ${collapsed ? "md:w-16" : "md:w-72"}`}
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

        {/* The full panel. Its fixed minimum width keeps text from wrapping
            while the aside animates open. */}
        <div
          className={`h-full min-h-0 flex-col md:min-w-[18rem]
            ${collapsed ? "flex md:hidden" : "flex"}`}
        >
          <div className="flex items-center gap-1 px-3 py-3">
            <img
              src={darkMode ? "/logo_dark.png" : "/logo_light.png"}
              alt="DocTrace"
              className="h-7"
            />
            <div className="ml-auto flex items-center gap-1">
              <IconButton
                label="Toggle dark mode"
                onClick={onToggleDark}
                icon={darkMode ? <Sun size={17} /> : <Moon size={17} />}
              />
              <IconButton
                label="Collapse sidebar"
                onClick={onToggleCollapsed}
                className="hidden md:inline-flex"
                icon={<PanelLeftClose size={17} />}
              />
              <IconButton
                label="Close menu"
                onClick={onCloseMobile}
                className="md:hidden"
                icon={<X size={18} />}
              />
            </div>
          </div>

          <div className="px-3">
            <button
              type="button"
              onClick={onNewChat}
              title="New chat"
              className={`flex w-full items-center gap-2 rounded-xl border border-border-light
                py-2.5 text-sm font-medium text-slate-700 transition-colors hover:border-accent
                hover:bg-accent/5 hover:text-accent active:scale-[0.98] dark:border-border-dark
                dark:text-ink-dark dark:hover:bg-accent/10 justify-center px-3`}
            >
              <Plus size={16} />
              <span>New chat</span>
            </button>
          </div>

          <div className="mt-5 px-3">
            <SectionLabel icon={<UploadCloud size={12} />}>
              Sources ({documents.length})
            </SectionLabel>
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
              className={`flex flex-col items-center gap-1 rounded-xl border
                border-dashed px-3 py-4 text-center text-xs transition-colors
                ${isUploading ? "cursor-progress" : "cursor-pointer"}
                ${isDragging ? "border-accent bg-accent/5" : "border-border-light hover:border-accent/60 dark:border-border-dark"}`}
            >
              {isUploading ? (
                <Loader2 size={20} className="animate-spin text-accent" />
              ) : (
                <UploadCloud size={20} className="text-muted-light dark:text-muted-dark" />
              )}
              <span className="text-muted-light dark:text-muted-dark" aria-live="polite">
                {isUploading
                  ? `Uploading and indexing ${uploadingCount} file(s)...`
                  : "Drop .pdf, .docx, .txt, .md or click to upload"}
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
              <p className="mt-2 text-xs text-muted-light dark:text-muted-dark">{uploadNotice}</p>
            )}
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
                    className="flex items-center gap-2 rounded-lg bg-slate-50 px-2 py-1.5
                      transition-colors dark:bg-elevated-dark"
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
                className="mt-1 text-xs font-medium text-accent hover:underline"
              >
                Clear scope ({docScope.length} selected)
              </button>
            )}
          </div>

          <div
            className="mt-5 min-h-0 flex-1 overflow-y-auto px-3 pb-4 scrollbar-thin"
          >
            <SectionLabel icon={<MessageSquare size={12} />}>Chats</SectionLabel>
            <div className="space-y-1">
              {conversations.map((conv) => (
                <div
                  key={conv.conversation_id}
                  className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 text-sm
                    transition-colors
                    ${
                      conv.conversation_id === activeConversationId
                        ? "bg-accent/10 text-accent"
                        : "text-slate-700 hover:bg-slate-100 dark:text-ink-dark dark:hover:bg-elevated-dark"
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
              {conversations.length === 0 && (
                <p className="px-1 text-xs text-muted-light dark:text-muted-dark">
                  No conversations yet.
                </p>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 border-t border-border-light px-3 py-2.5
            dark:border-border-dark">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full
              bg-accent/10 text-sm font-semibold text-accent">
              {user.display_name.charAt(0).toUpperCase()}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium dark:text-ink-dark">
                {user.display_name}
              </div>
              <div className="truncate text-xs text-muted-light dark:text-muted-dark">
                {user.email}
              </div>
            </div>
            <IconButton label="Log out" onClick={onLogout} icon={<LogOut size={16} />} />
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
      className={`inline-flex rounded-full p-2 text-slate-500 transition-colors
        hover:bg-slate-100 active:scale-95 dark:text-muted-dark dark:hover:bg-elevated-dark
        ${className}`}
    >
      {icon}
    </button>
  );
}

/** What the sidebar shows on desktop when collapsed: a narrow column of
 *  icons. Actions come first, account controls sit at the bottom, and the
 *  sections that need room (sources, chats) open the full panel. */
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
      className="hidden h-full w-16 flex-col items-center gap-1 py-3 md:flex"
    >
      <IconButton
        label="Expand sidebar"
        onClick={onExpand}
        icon={<PanelLeftOpen size={18} />}
      />
      <button
        type="button"
        onClick={onNewChat}
        aria-label="New chat"
        title="New chat"
        className="mt-2 inline-flex h-10 w-10 items-center justify-center rounded-xl border
          border-border-light text-slate-700 transition-colors hover:border-accent
          hover:bg-accent/5 hover:text-accent active:scale-95 dark:border-border-dark
          dark:text-ink-dark dark:hover:bg-accent/10"
      >
        <Plus size={18} />
      </button>

      <div className="my-2 h-px w-8 bg-border-light dark:bg-border-dark" />

      <RailButton
        label={isUploading ? "Uploading sources..." : `Sources (${documentCount})`}
        onClick={onExpand}
        count={documentCount}
        icon={
          isUploading ? (
            <Loader2 size={18} className="animate-spin text-accent" />
          ) : (
            <FileText size={18} />
          )
        }
      />
      <RailButton
        label={`Chats (${conversationCount})`}
        onClick={onExpand}
        count={conversationCount}
        icon={<MessageSquare size={18} />}
      />

      <div className="mt-auto flex flex-col items-center gap-1">
        <IconButton
          label={darkMode ? "Switch to light mode" : "Switch to dark mode"}
          onClick={onToggleDark}
          icon={darkMode ? <Sun size={18} /> : <Moon size={18} />}
        />
        <div className="my-1 h-px w-8 bg-border-light dark:bg-border-dark" />
        <div
          title={`${user.display_name}\n${user.email}`}
          aria-label={`Signed in as ${user.display_name}`}
          className="flex h-8 w-8 items-center justify-center rounded-full bg-accent/10
            text-sm font-semibold text-accent"
        >
          {user.display_name.charAt(0).toUpperCase()}
        </div>
        <IconButton label="Log out" onClick={onLogout} icon={<LogOut size={17} />} />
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
      className="relative inline-flex h-10 w-10 items-center justify-center rounded-xl
        text-slate-500 transition-colors hover:bg-slate-100 hover:text-accent active:scale-95
        dark:text-muted-dark dark:hover:bg-elevated-dark"
    >
      {icon}
      {count > 0 && (
        <span
          aria-hidden="true"
          className="absolute right-0.5 top-0.5 flex h-4 min-w-4 items-center justify-center
            rounded-full bg-accent px-1 text-[0.6rem] font-semibold leading-none text-white"
        >
          {count > 99 ? "99+" : count}
        </span>
      )}
    </button>
  );
}

function SectionLabel({
  children,
  icon,
}: {
  children: React.ReactNode;
  icon?: React.ReactNode;
}) {
  return (
    <div className="mb-1.5 ml-0.5 flex items-center gap-1.5 text-[0.74rem] font-semibold
      uppercase tracking-wide text-muted-light dark:text-muted-dark">
      {icon}
      {children}
    </div>
  );
}
