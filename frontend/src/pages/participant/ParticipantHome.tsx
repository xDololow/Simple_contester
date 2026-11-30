import { useCallback, useEffect, useState } from "react";
import { API_BASE } from "../../api/client";
import { FlashMessage } from "../../components/shared";
import { translateApiError, useI18n } from "../../i18n";
import type { ApiClient, Clarification, Contest, ContestLiveEvent, ContestRegistration, Flash, ParticipantContest, ScoreboardRow, Submission, Task, User } from "../../types";
import { emptyFlash, errorText, formatDate, formatScore, parseApiDate, verdictClass } from "../../utils/format";
import { ClarificationsBox, SubmitBox, TaskStatement } from "../contest/ContestView";

type PlayerView = "contests" | "problems" | "solve" | "standings" | "questions";

const STATUS_RANK: Record<Contest["status"], number> = {
  running: 0,
  scheduled: 1,
  finished: 2,
  archived: 3,
  draft: 4
};

export function ParticipantHome({
  api,
  me,
  token,
  siteTimezone
}: {
  api: ApiClient;
  me: User;
  token: string;
  siteTimezone: string;
}) {
  const { t } = useI18n();
  const [now, setNow] = useState(() => Date.now());
  const [contests, setContests] = useState<Contest[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [view, setView] = useState<PlayerView>("contests");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [submissions, setSubmissions] = useState<Submission[]>([]);
  const [scoreboard, setScoreboard] = useState<ScoreboardRow[]>([]);
  const [scoreboardFrozen, setScoreboardFrozen] = useState(false);
  const [scoreboardVisibility, setScoreboardVisibility] = useState<Contest["scoreboard_visibility"]>("public");
  const [clarifications, setClarifications] = useState<Clarification[]>([]);
  const [registration, setRegistration] = useState<ContestRegistration | null>(null);
  const [hasAccess, setHasAccess] = useState(true);
  const [windowState, setWindowState] = useState<ParticipantContest | null>(null);
  const [selectedTaskId, setSelectedTaskId] = useState<number | null>(null);
  const [flash, setFlash] = useState<Flash>(emptyFlash);
  const [registrationLoading, setRegistrationLoading] = useState(false);
  const contest = contests.find((item) => item.id === selectedId) || null;
  const selectedTask = tasks.find((task) => task.id === selectedTaskId) || null;
  const startsAt = contest ? parseApiDate(contest.starts_at).getTime() : 0;
  const outsideWindow = contest ? isOutsideWindow(contest, now) : false;
  const notStarted = Boolean(contest) && Number.isFinite(startsAt) && now < startsAt;
  const attemptLocked = Boolean(contest) && contest.time_mode === "individual" && !notStarted && (!windowState?.started_at || !windowState.deadline_at);
  const locked = notStarted || attemptLocked;
  const progress = buildProgress(tasks, submissions);
  const taskSubmissions = submissions.filter((submission) => submission.task_id === selectedTaskId);

  const loadContests = useCallback(async () => {
    const next = await api<Contest[]>("/api/contests");
    setContests([...next].sort((left, right) => STATUS_RANK[left.status] - STATUS_RANK[right.status] || left.title.localeCompare(right.title)));
  }, [api]);

  const applyLive = useCallback((live: ContestLiveEvent) => {
    setSubmissions(live.submissions);
    setScoreboard(live.scoreboard);
    setScoreboardFrozen(Boolean(live.scoreboard_frozen));
    setScoreboardVisibility(live.scoreboard_visibility ?? "public");
  }, []);

  const loadContest = useCallback(async (contestId: number, current: Contest) => {
    setFlash(emptyFlash);
    if (current.registration_enabled) {
      const nextRegistration = await api<ContestRegistration | null>(`/api/contests/${contestId}/registration`);
      setRegistration(nextRegistration);
    } else {
      setRegistration(null);
    }
    if (Date.now() < parseApiDate(current.starts_at).getTime()) {
      setHasAccess(true);
      setTasks([]);
      setSubmissions([]);
      return;
    }
    if (current.time_mode === "individual") {
      const nextWindow = await api<ParticipantContest | null>(`/api/contests/${contestId}/participant-window`);
      setWindowState(nextWindow);
      if (!nextWindow?.started_at || !nextWindow.deadline_at) {
        setHasAccess(true);
        setTasks([]);
        return;
      }
    } else {
      setWindowState(null);
    }
    const [nextTasks, live, nextClarifications] = await Promise.all([
      api<Task[]>(`/api/contests/${contestId}/tasks`),
      api<ContestLiveEvent>(`/api/contests/${contestId}/live-snapshot`),
      api<Clarification[]>(`/api/contests/${contestId}/clarifications`)
    ]);
    setHasAccess(true);
    setTasks(nextTasks);
    applyLive(live);
    setClarifications(nextClarifications);
    setSelectedTaskId((taskId) => taskId ?? nextTasks[0]?.id ?? null);
  }, [api, applyLive]);

  useEffect(() => {
    loadContests().catch((error) => setFlash({ kind: "error", text: translateApiError(t, error) }));
    const interval = window.setInterval(() => loadContests().catch(console.error), 15000);
    return () => window.clearInterval(interval);
  }, [loadContests]);

  useEffect(() => {
    const interval = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(interval);
  }, []);

  useEffect(() => {
    if (!contest) return;
    let cancelled = false;
    loadContest(contest.id, contest).catch((error) => {
      if (cancelled) return;
      const message = errorText(error);
      if (message === "Contest is not available") {
        setHasAccess(false);
        setTasks([]);
        return;
      }
      setFlash({ kind: "error", text: translateApiError(t, error) });
    });
    return () => {
      cancelled = true;
    };
  }, [contest, loadContest]);

  useEffect(() => {
    if (!contest || !token || locked || !hasAccess || typeof EventSource === "undefined") return;
    const source = new EventSource(`${API_BASE}/api/contests/${contest.id}/events?token=${encodeURIComponent(token)}`);
    source.addEventListener("contest", (event) => {
      applyLive(JSON.parse((event as MessageEvent).data) as ContestLiveEvent);
    });
    return () => source.close();
  }, [applyLive, contest, hasAccess, locked, token]);

  async function openContest(next: Contest) {
    setSelectedId(next.id);
    setSelectedTaskId(null);
    setHasAccess(true);
    setView("problems");
  }

  async function requestRegistration() {
    if (!contest) return;
    setRegistrationLoading(true);
    setFlash(emptyFlash);
    try {
      const nextRegistration = await api<ContestRegistration>(`/api/contests/${contest.id}/registration`, { method: "POST" });
      setRegistration(nextRegistration);
      if (nextRegistration.can_access || nextRegistration.status === "approved") {
        setHasAccess(true);
        await loadContest(contest.id, contest);
      }
    } catch (error) {
      setFlash({ kind: "error", text: translateApiError(t, error) });
    } finally {
      setRegistrationLoading(false);
    }
  }

  async function startAttempt() {
    if (!contest) return;
    setFlash(emptyFlash);
    try {
      const nextWindow = await api<ParticipantContest>(`/api/contests/${contest.id}/start`, { method: "POST" });
      setWindowState(nextWindow);
      await loadContest(contest.id, contest);
    } catch (error) {
      setFlash({ kind: "error", text: translateApiError(t, error) });
    }
  }

  function openProblem(taskId: number) {
    setSelectedTaskId(taskId);
    setView("solve");
  }

  return (
    <section className="player">
      <FlashMessage flash={flash} />
      {view === "contests" || !contest ? (
        <>
          <div className="player-head">
            <div>
              <h2>{t("player.available")}</h2>
              <p className="muted">{t("player.pickContest")}</p>
            </div>
            <span className="muted">{contests.length}</span>
          </div>
          {contests.length ? (
            <div className="player-grid">
              {contests.map((item) => {
                const closed = isOutsideWindow(item, now);
                return (
                  <article key={item.id} className={closed ? "player-card unavailable" : "player-card"}>
                    <div className="player-card-head">
                      <h3>{item.title}</h3>
                      <span className="pill">{t(`status.${item.status}`)}</span>
                    </div>
                    {item.description && <p className="player-excerpt">{excerpt(item.description)}</p>}
                    <div className="player-meta">
                      <span>{t(`common.${item.participation_mode}`)}</span>
                      <span>{formatDate(item.starts_at, siteTimezone)} – {formatDate(item.ends_at, siteTimezone)}</span>
                      <span>{remainingLabel(item, now, t)}</span>
                    </div>
                    {closed ? (
                      <p className="player-closed">{t("error.contestOutsideWindow")}</p>
                    ) : (
                      <button type="button" onClick={() => openContest(item)}>{t("player.openProblems")}</button>
                    )}
                  </article>
                );
              })}
            </div>
          ) : (
            <p className="muted">{t("nav.noContests")}</p>
          )}
        </>
      ) : (
        <>
          <div className="player-head">
            <div>
              <button type="button" onClick={() => { setSelectedId(null); setView("contests"); }}>{t("player.backToContests")}</button>
              <h2>{contest.title}</h2>
              <p className="muted">{formatDate(contest.starts_at, siteTimezone)} – {formatDate(contest.ends_at, siteTimezone)}</p>
            </div>
            <span className="pill">{t(`status.${contest.status}`)}</span>
          </div>
          {outsideWindow ? (
            <article className="player-card unavailable">
              <p className="player-closed">{t("error.contestOutsideWindow")}</p>
            </article>
          ) : !hasAccess ? (
            <article className="player-card">
              <h3>{t("registration.requestAccess")}</h3>
              <p className="muted">{t("registration.participantSubtitle")}</p>
              <div className="player-toolbar">
                <span className={registration?.status === "rejected" ? "pill warn" : "pill"}>
                  {registration ? t(`registration.status.${registration.status}`) : t("registration.notRequested")}
                </span>
                {!registration && <button type="button" onClick={requestRegistration} disabled={registrationLoading}>{t("registration.requestAccess")}</button>}
              </div>
            </article>
          ) : notStarted ? (
            <article className="player-card">
              <span className="pill">{t("contest.startCountdown")}</span>
              <strong className="player-clock">{formatClock(startsAt - now)}</strong>
              <p className="muted">{t("contest.startsSoonSubtitle")}</p>
            </article>
          ) : attemptLocked ? (
            <article className="player-card">
              <span className="pill">{t("contest.individualStartRequired")}</span>
              <strong>{contest.individual_duration_minutes ?? "-"} {t("table.minutes").toLowerCase()}</strong>
              <p className="muted">{t("contest.individualStartDescription")}</p>
              <button type="button" onClick={startAttempt}>{t("contest.startAttempt")}</button>
            </article>
          ) : view === "solve" && selectedTask ? (
            <div className="player-solve">
              <div className="player-toolbar">
                <button type="button" onClick={() => setView("problems")}>{t("player.backToProblems")}</button>
              </div>
              <TaskStatement task={selectedTask} />
              <SubmitBox api={api} contestId={contest.id} task={selectedTask} onSubmitted={() => api<ContestLiveEvent>(`/api/contests/${contest.id}/live-snapshot`).then(applyLive).catch((error) => setFlash({ kind: "error", text: translateApiError(t, error) }))} />
              <article className="player-card">
                <h3>{t("player.mySubmissions")}</h3>
                {taskSubmissions.length ? (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr><th>{t("table.id")}</th><th>{t("table.lang")}</th><th>{t("table.verdict")}</th><th>{t("table.score")}</th><th>{t("table.created")}</th></tr>
                      </thead>
                      <tbody>
                        {taskSubmissions.map((submission) => (
                          <tr key={submission.id}>
                            <td>#{submission.id}</td>
                            <td>{submission.language}</td>
                            <td><span className={verdictClass(submission.verdict)}>{t(`verdict.${submission.verdict}`)}</span></td>
                            <td>{formatScore(submission.score)}</td>
                            <td>{formatDate(submission.created_at, siteTimezone)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="muted">{t("task.notSubmitted")}</p>
                )}
              </article>
            </div>
          ) : view === "standings" ? (
            <div className="player-solve">
              <button type="button" onClick={() => setView("problems")}>{t("player.backToProblems")}</button>
              <ScoreTable contest={contest} me={me} tasks={tasks} rows={scoreboard} frozen={scoreboardFrozen} visibility={scoreboardVisibility} />
            </div>
          ) : view === "questions" ? (
            <div className="player-solve">
              <button type="button" onClick={() => setView("problems")}>{t("player.backToProblems")}</button>
              <ClarificationsBox
                api={api}
                contestId={contest.id}
                tasks={tasks}
                clarifications={clarifications}
                siteTimezone={siteTimezone}
                onRefresh={async () => setClarifications(await api<Clarification[]>(`/api/contests/${contest.id}/clarifications`))}
              />
            </div>
          ) : (
            <>
              <div className="player-toolbar">
                <button type="button" onClick={() => setView("standings")}>{t("player.standings")}</button>
                <button type="button" onClick={() => setView("questions")}>{t("player.questions")}</button>
                <span className="muted">{t("task.solvedCount")}: {tasks.filter((task) => progress[task.id]?.solved).length}/{tasks.length}</span>
              </div>
              {tasks.length ? (
                <div className="player-grid">
                  {tasks.map((task, index) => {
                    const item = progress[task.id];
                    return (
                      <button key={task.id} type="button" className={item?.solved ? "player-card solved" : "player-card"} onClick={() => openProblem(task.id)}>
                        <div className="player-card-head">
                          <span className="player-letter">{problemLetter(index)}</span>
                          <h3>{task.title}</h3>
                        </div>
                        <div className="player-meta">
                          <span>{formatScore(item?.bestScore ?? 0)} / {formatScore(task.points)} {t("common.points")}</span>
                          <span>{item?.solved ? t("task.solved") : item?.attempts ? t("task.attempts", { count: item.attempts }) : t("task.notSubmitted")}</span>
                        </div>
                        <span>{t("player.solve")}</span>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <p className="muted">{t("empty.tasksTitle")}</p>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

function ScoreTable({
  contest,
  me,
  tasks,
  rows,
  frozen,
  visibility
}: {
  contest: Contest;
  me: User;
  tasks: Task[];
  rows: ScoreboardRow[];
  frozen: boolean;
  visibility: Contest["scoreboard_visibility"];
}) {
  const { t } = useI18n();
  if (visibility === "hidden") return <p className="muted">{t("scoreboard.hiddenText")}</p>;
  return (
    <article className="player-card">
      <div className="player-card-head">
        <h3>{t("title.scoreboard")}</h3>
        {frozen && <span className="pill warn">{t("scoreboard.frozenBadge")}</span>}
      </div>
      {rows.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{contest.participation_mode === "team" ? t("table.team") : t("table.user")}</th>
                <th>{t("table.points")}</th>
                {tasks.map((task, index) => <th key={task.id}>{problemLetter(index)}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.user_id} className={contest.participation_mode !== "team" && row.user_id === me.id ? "self" : ""}>
                  <td>{contest.participation_mode === "team" ? row.team_name || row.display_name : row.display_name}</td>
                  <td>{formatScore(row.score)}</td>
                  {row.cells.map((cell) => <td key={cell.task_id}>{cell.solved ? `+${cell.attempts > 1 ? cell.attempts - 1 : ""}` : cell.attempts ? `-${cell.attempts}` : ""}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted">{t("empty.scoreboardText")}</p>
      )}
    </article>
  );
}

function buildProgress(tasks: Task[], submissions: Submission[]) {
  const ids = new Set(tasks.map((task) => task.id));
  const progress: Record<number, { bestScore: number; attempts: number; solved: boolean }> = {};
  for (const submission of submissions) {
    if (!ids.has(submission.task_id)) continue;
    const current = progress[submission.task_id] ?? { bestScore: 0, attempts: 0, solved: false };
    current.attempts += 1;
    current.bestScore = Math.max(current.bestScore, submission.score);
    current.solved = current.solved || submission.verdict === "Accepted";
    progress[submission.task_id] = current;
  }
  return progress;
}

function problemLetter(index: number) {
  return index < 26 ? String.fromCharCode(65 + index) : String(index + 1);
}

function isOutsideWindow(contest: Contest, now: number) {
  const startsAt = parseApiDate(contest.starts_at).getTime();
  const endsAt = parseApiDate(contest.ends_at).getTime();
  return !Number.isFinite(startsAt) || !Number.isFinite(endsAt) || now < startsAt || now > endsAt;
}

function excerpt(value: string) {
  const text = value.replace(/[#*`]/g, "").replace(/\s+/g, " ").trim();
  return text.length > 140 ? `${text.slice(0, 137)}...` : text;
}

function remainingLabel(contest: Contest, now: number, t: (key: string, vars?: Record<string, string | number>) => string) {
  const startsAt = parseApiDate(contest.starts_at).getTime();
  const endsAt = parseApiDate(contest.ends_at).getTime();
  if (now < startsAt) return t("overview.untilStart", { time: formatDuration(startsAt - now, t) });
  if (now >= endsAt || contest.status === "finished") return t("overview.ended");
  return formatDuration(endsAt - now, t);
}

function formatDuration(ms: number, t: (key: string, vars?: Record<string, string | number>) => string) {
  const totalMinutes = Math.max(0, Math.ceil(ms / 60000));
  const days = Math.floor(totalMinutes / 1440);
  const hours = Math.floor((totalMinutes % 1440) / 60);
  const minutes = totalMinutes % 60;
  if (days > 0) return t("duration.daysHours", { days, hours });
  if (hours > 0) return t("duration.hoursMinutes", { hours, minutes });
  return t("duration.minutes", { minutes });
}

function formatClock(ms: number) {
  const totalSeconds = Math.max(0, Math.ceil(ms / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return [hours, minutes, seconds].map((part) => String(part).padStart(2, "0")).join(":");
}
