import { useEffect, useId, useRef } from "react";
import { useI18n } from "../i18n";

type GuideSection = {
  id: string;
  titleKey: string;
  bodyKey: string;
  image?: { src: string; width: number; height: number; altKey: string };
};

const SECTIONS: GuideSection[] = [
  { id: "login", titleKey: "guide.login.title", bodyKey: "guide.login.body", image: { src: "/guide/login.webp", width: 960, height: 600, altKey: "guide.login.title" } },
  { id: "contests", titleKey: "guide.contests.title", bodyKey: "guide.contests.body", image: { src: "/guide/contests.webp", width: 960, height: 600, altKey: "guide.contests.title" } },
  { id: "statement", titleKey: "guide.statement.title", bodyKey: "guide.statement.body", image: { src: "/guide/statement.webp", width: 960, height: 600, altKey: "guide.statement.title" } },
  { id: "submit", titleKey: "guide.submit.title", bodyKey: "guide.submit.body", image: { src: "/guide/submit.webp", width: 621, height: 338, altKey: "guide.submit.title" } },
  { id: "languages", titleKey: "guide.languages.title", bodyKey: "guide.languages.body" },
  { id: "submissions", titleKey: "guide.submissions.title", bodyKey: "guide.submissions.body", image: { src: "/guide/submissions.webp", width: 960, height: 600, altKey: "guide.submissions.title" } },
  { id: "verdicts", titleKey: "guide.verdicts.title", bodyKey: "guide.verdicts.body" },
  { id: "standings", titleKey: "guide.standings.title", bodyKey: "guide.standings.body", image: { src: "/guide/standings.webp", width: 960, height: 600, altKey: "guide.standings.title" } },
  { id: "modes", titleKey: "guide.modes.title", bodyKey: "guide.modes.body" },
  { id: "timers", titleKey: "guide.timers.title", bodyKey: "guide.timers.body" }
];

export function ParticipantGuide({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useI18n();
  const titleId = useId();
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeRef.current?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = previous;
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="guide-backdrop" onClick={onClose}>
      <div
        className="guide-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="guide-head">
          <h2 id={titleId}>{t("guide.title")}</h2>
          <button ref={closeRef} type="button" onClick={onClose} aria-label={t("guide.close")}>{t("common.close")}</button>
        </div>
        <div className="guide-body">
          <nav className="guide-toc" aria-label={t("guide.title")}>
            <ol>
              {SECTIONS.map((section) => (
                <li key={section.id}>
                  <a href={`#guide-${section.id}`}>{t(section.titleKey)}</a>
                </li>
              ))}
            </ol>
          </nav>
          <div className="guide-sections">
            {SECTIONS.map((section) => (
              <section key={section.id} id={`guide-${section.id}`} className="guide-section">
                <h3>{t(section.titleKey)}</h3>
                <p>{t(section.bodyKey)}</p>
                {section.image && (
                  <img
                    src={section.image.src}
                    alt={t(section.image.altKey)}
                    width={section.image.width}
                    height={section.image.height}
                  />
                )}
              </section>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
