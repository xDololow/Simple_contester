import { useMemo, useRef, useState, type DragEvent, type ClipboardEvent, type ChangeEvent } from "react";
import DOMPurify from "dompurify";
import MarkdownIt from "markdown-it";
import { API_BASE } from "../api/client";
import { useI18n } from "../i18n";

const markdown = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
  typographer: false
});

const PURIFY_CONFIG = {
  ALLOWED_TAGS: ["p", "br", "strong", "em", "b", "i", "s", "h1", "h2", "h3", "ul", "ol", "li", "pre", "code", "blockquote", "a", "img", "hr", "table", "thead", "tbody", "tr", "th", "td"],
  ALLOWED_ATTR: ["href", "src", "alt", "title"],
  ALLOW_DATA_ATTR: false,
  ALLOWED_URI_REGEXP: /^(?:https?:\/\/[^\s]+|mailto:[^\s]+|\/api\/media\/images\/[0-9a-f]{32})$/i
};

export function renderMarkdown(source: string): string {
  return DOMPurify.sanitize(markdown.render(source || ""), PURIFY_CONFIG);
}

export function MarkdownContent({ value, className }: { value: string; className?: string }) {
  const html = useMemo(() => renderMarkdown(value), [value]);
  const classes = ["markdown-body", className].filter(Boolean).join(" ");
  if (!value.trim()) return <div className={classes} />;
  return <div className={classes} dangerouslySetInnerHTML={{ __html: html }} />;
}

type MarkdownEditorProps = {
  value: string;
  onChange: (value: string) => void;
  label?: string;
  required?: boolean;
  className?: string;
  textareaClassName?: string;
};

type Tool = "bold" | "italic" | "heading" | "list" | "code" | "link" | "imageUpload" | "imageUrl";

export function MarkdownEditor({ value, onChange, label, required, className, textareaClassName }: MarkdownEditorProps) {
  const { t } = useI18n();
  const areaRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<"edit" | "preview">("edit");
  const [dragging, setDragging] = useState(false);
  const [message, setMessage] = useState("");

  function applySnippet(before: string, after = "", fallback = "") {
    const area = areaRef.current;
    const start = area?.selectionStart ?? value.length;
    const end = area?.selectionEnd ?? value.length;
    const selected = value.slice(start, end) || fallback;
    const next = `${value.slice(0, start)}${before}${selected}${after}${value.slice(end)}`;
    onChange(next);
    const cursor = start + before.length + selected.length;
    requestAnimationFrame(() => {
      area?.focus();
      area?.setSelectionRange(cursor, cursor);
    });
  }

  function applyLinePrefix(prefix: string) {
    const area = areaRef.current;
    const start = area?.selectionStart ?? 0;
    const lineStart = value.lastIndexOf("\n", Math.max(0, start - 1)) + 1;
    const next = `${value.slice(0, lineStart)}${prefix}${value.slice(lineStart)}`;
    onChange(next);
    requestAnimationFrame(() => {
      area?.focus();
      const cursor = start + prefix.length;
      area?.setSelectionRange(cursor, cursor);
    });
  }

  function insert(text: string) {
    const area = areaRef.current;
    const start = area?.selectionStart ?? value.length;
    const end = area?.selectionEnd ?? value.length;
    const next = `${value.slice(0, start)}${text}${value.slice(end)}`;
    onChange(next);
    requestAnimationFrame(() => {
      area?.focus();
      const cursor = start + text.length;
      area?.setSelectionRange(cursor, cursor);
    });
  }

  async function uploadImage(file: File) {
    setMessage("");
    const token = localStorage.getItem("token") || "";
    const body = new FormData();
    body.append("file", file);
    try {
      const response = await fetch(`${API_BASE}/api/media/images`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body
      });
      const payload = await response.json().catch(() => ({ detail: response.statusText }));
      if (!response.ok) {
        const detail = Array.isArray(payload.detail) ? payload.detail.join(", ") : String(payload.detail || t("markdown.uploadFailed"));
        setMessage(detail);
        return;
      }
      const alt = file.name.replace(/\.[^.]+$/, "");
      insert(`![${alt}](${payload.url})`);
    } catch {
      setMessage(t("markdown.uploadFailed"));
    }
  }

  function onTool(tool: Tool) {
    if (tool === "bold") applySnippet("**", "**", t("markdown.bold"));
    if (tool === "italic") applySnippet("*", "*", t("markdown.italic"));
    if (tool === "heading") applyLinePrefix("## ");
    if (tool === "list") applyLinePrefix("- ");
    if (tool === "code") {
      const area = areaRef.current;
      const start = area?.selectionStart ?? 0;
      const end = area?.selectionEnd ?? 0;
      const selected = value.slice(start, end);
      if (selected.includes("\n")) applySnippet("```\n", "\n```", t("markdown.code"));
      else applySnippet("`", "`", t("markdown.code"));
    }
    if (tool === "link") {
      const url = window.prompt(t("markdown.linkPrompt"), "https://");
      if (!url) return;
      applySnippet("[", `](${url})`, t("markdown.link"));
    }
    if (tool === "imageUrl") {
      const url = window.prompt(t("markdown.imageUrlPrompt"), "https://");
      if (!url) return;
      const alt = window.prompt(t("markdown.altPrompt"), "") || "";
      insert(`![${alt}](${url})`);
    }
    if (tool === "imageUpload") fileRef.current?.click();
  }

  function onFiles(files: FileList | File[]) {
    const list = Array.from(files);
    list.filter((file) => file.type.startsWith("image/")).forEach((file) => { void uploadImage(file); });
  }

  function onPaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const files = event.clipboardData?.files;
    if (files && files.length) {
      event.preventDefault();
      onFiles(files);
    }
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    if (event.dataTransfer.files.length) onFiles(event.dataTransfer.files);
  }

  function onFileInput(event: ChangeEvent<HTMLInputElement>) {
    if (event.target.files?.length) onFiles(event.target.files);
    event.target.value = "";
  }

  const tools: Array<{ id: Tool; mark: string; label: string }> = [
    { id: "bold", mark: "B", label: t("markdown.bold") },
    { id: "italic", mark: "I", label: t("markdown.italic") },
    { id: "heading", mark: "H", label: t("markdown.heading") },
    { id: "list", mark: "•", label: t("markdown.list") },
    { id: "code", mark: "</>", label: t("markdown.code") },
    { id: "link", mark: t("markdown.link"), label: t("markdown.link") },
    { id: "imageUpload", mark: t("markdown.imageUpload"), label: t("markdown.imageUpload") },
    { id: "imageUrl", mark: t("markdown.imageUrl"), label: t("markdown.imageUrl") }
  ];

  return (
    <div
      className={["markdown-editor", dragging ? "dragover" : "", className].filter(Boolean).join(" ")}
      onDragEnter={(event) => { event.preventDefault(); setDragging(true); }}
      onDragOver={(event) => event.preventDefault()}
      onDragLeave={(event) => { if (event.currentTarget === event.target) setDragging(false); }}
      onDrop={onDrop}
    >
      {label && <span className="markdown-editor-label">{label}</span>}
      <div className="markdown-editor-bar">
        <div className="markdown-toolbar" role="toolbar" aria-label={t("markdown.toolbar")}>
          {tools.map((tool) => (
            <button key={tool.id} type="button" className="small" aria-label={tool.label} title={tool.label} onClick={() => onTool(tool.id)}>
              {tool.mark}
            </button>
          ))}
        </div>
        <div className="segmented">
          <button type="button" className={mode === "edit" ? "active" : ""} onClick={() => setMode("edit")}>{t("task.editMarkdown")}</button>
          <button type="button" className={mode === "preview" ? "active" : ""} onClick={() => setMode("preview")}>{t("task.previewMarkdown")}</button>
        </div>
      </div>
      <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/gif,image/webp" hidden onChange={onFileInput} />
      {mode === "preview" && required ? <input type="text" value={value} required readOnly hidden tabIndex={-1} /> : null}
      {mode === "edit" ? (
        <textarea
          ref={areaRef}
          value={value}
          required={required}
          className={textareaClassName}
          onChange={(event) => onChange(event.target.value)}
          onPaste={onPaste}
        />
      ) : value.trim() ? (
        <MarkdownContent className="markdown-preview" value={value} />
      ) : (
        <div className="markdown-preview"><p className="muted">{t("markdown.emptyPreview")}</p></div>
      )}
      {message && <p className="error">{message}</p>}
    </div>
  );
}
