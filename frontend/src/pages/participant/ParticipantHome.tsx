import { useCallback, useEffect, useMemo, useState } from "react";
import { API_BASE } from "../../api/client";
import { MarkdownContent } from "../../components/Markdown";
import { FlashMessage } from "../../components/shared";
import { translateApiError, useI18n } from "../../i18n";
import type { ApiClient, Clarification, Contest, ContestLiveEvent, ContestRegistration, Flash, ParticipantContest, ScoreboardRow, Submission, SubmissionDetail, Task, User } from "../../types";
import { emptyFlash, errorText, formatDate, formatScore, formatScoreboardCell, parseApiDate, verdictClass } from "../../utils/format";
import { serverNow, useServerClockReady, useServerNow } from "../../utils/serverClock";
import { ClarificationsBox, SubmitBox, TaskStatement } from "../contest/ContestView";

type PlayerView = "contests" | "problems" | "solve" | "standings" | "questions";
type ContestFilter = "current" | "finished" | "all";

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
  const now = useServerNow();
  const clockReady = useServerClockReady();
  const [contests, setContests] = useState<Contest[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [view, setView] = useState<PlayerView>("contests");
  const [filter, setFilter] = useState<ContestFilter>("all");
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
  const [selectedSubmissionId, setSelectedSubmissionId] = useState<number | null>(null);
  const [submissionDetail, setSubmissionDetail] = useState<SubmissionDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [detailLoading, setDetailLoading] = useState(false);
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
  const { currentContests, finishedContests } = useMemo(() => splitContests(contests, now), [contests, now]);
  const visibleCurrent = filter === "finished" ? [] : currentContests;
  const visibleFinished = filter === "current" ? [] : finishedContests;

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
    if (serverNow() < parseApiDate(current.starts_at).getTime()) {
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
  }, [loadContests, t]);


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
  }, [contest, loadContest, t, notStarted, clockReady]);

  useEffect(() => {
    if (!contest || !token || locked || !hasAccess || typeof EventSource === "undefined") return;
    const source = new EventSource(`${API_BASE}/api/contests/${contest.id}/events?token=${encodeURIComponent(token)}`);
    source.addEventListener("contest", (event) => {
      applyLive(JSON.parse((event as MessageEvent).data) as ContestLiveEvent);
    });
    return () => source.close();
  }, [applyLive, contest, hasAccess, locked, token]);

  useEffect(() => {
    setSelectedSubmissionId(null);
    setSubmissionDetail(null);
    setDetailError("");
  }, [selectedTaskId]);

  useEffect(() => {
    if (!selectedSubmissionId) {
      setSubmissionDetail(null);
      setDetailError("");
      setDetailLoading(false);
      return;
    }
    let cancelled = false;
    setDetailLoading(true);
    setDetailError("");
    api<SubmissionDetail>(`/api/submissions/${selectedSubmissionId}/detail`)
      .then((detail) => {
        if (!cancelled) setSubmissionDetail(detail);
      })
      .catch((error) => {
        if (!cancelled) {
          setSubmissionDetail(null);
          setDetailError(translateApiError(t, error));
        }
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [api, selectedSubmissionId, submissions, t]);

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

  const headerClock = contest ? contestClock(contest, windowState, now, t) : "";

  return (
    <section className="player">
      <FlashMessage flash={flash} />
      {!clockReady ? (
        <p className="muted">{t("common.loading")}</p>
      ) : view === "contests" || !contest ? (
        <>
          <div className="player-head">
            <div>
              <h2>{t("player.available")}</h2>
              <p className="muted">{t("player.pickContest")}</p>
            </div>
            <div className="player-filters" role="group" aria-label={t("player.available")}>
              {(["current", "finished", "all"] as const).map((item) => (
                <button key={item} type="button" className={filter === item ? "active" : ""} aria-pressed={filter === item} onClick={() => setFilter(item)}>
                  {t(`player.filter${item[0].toUpperCase()}${item.slice(1)}` as "player.filterCurrent" | "player.filterFinished" | "player.filterAll")}
                </button>
              ))}
              <span className="muted">{visibleCurrent.length + visibleFinished.length}</span>
            </div>
          </div>
          {contests.length ? (
            <>
              {visibleCurrent.length > 0 && (
                <ContestTable
                  title={t("player.currentSection")}
                  contests={visibleCurrent}
                  now={now}
                  siteTimezone={siteTimezone}
                  t={t}
                  onOpen={openContest}
                />
              )}
              {visibleFinished.length > 0 && (
                <ContestTable
                  title={t("player.endedSection")}
                  contests={visibleFinished}
                  now={now}
                  siteTimezone={siteTimezone}
                  t={t}
                  onOpen={openContest}
                  secondary
                />
              )}
              {visibleCurrent.length === 0 && visibleFinished.length === 0 && (
                <p className="muted">{t("nav.noContests")}</p>
              )}
            </>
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
              <p className="muted">{formatShortRange(contest.starts_at, contest.ends_at, siteTimezone)} · {t(`common.${contest.participation_mode}`)}{contest.time_mode === "individual" ? ` · ${t("contest.individualTimer")}` : ""}</p>
            </div>
            <div className="player-head-meta">
              <span className="pill">{t(`status.${contest.status}`)}</span>
              {headerClock && <strong className="player-clock">{headerClock}</strong>}
            </div>
          </div>
          {outsideWindow && now < startsAt ? (
            <article className="player-notice">
              <p className="player-closed">{t("error.contestOutsideWindow")}</p>
            </article>
          ) : !hasAccess ? (
            <article className="player-notice">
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
            <article className="player-notice">
              <span className="pill">{t("contest.startCountdown")}</span>
              <strong className="player-clock">{formatClock(startsAt - now)}</strong>
              <p className="muted">{t("contest.startsSoonSubtitle")}</p>
            </article>
          ) : attemptLocked ? (
            <article className="player-notice">
              <span className="pill">{t("contest.individualStartRequired")}</span>
              <strong>{contest.individual_duration_minutes ?? "-"} {t("table.minutes").toLowerCase()}</strong>
              <p className="muted">{t("contest.individualStartDescription")}</p>
              <button type="button" onClick={startAttempt}>{t("contest.startAttempt")}</button>
            </article>
          ) : view === "solve" && selectedTask ? (
            <div className="player-solve player-solve-task">
              <div className="player-toolbar">
                <button type="button" onClick={() => setView("problems")}>{t("player.backToProblems")}</button>
                <button type="button" onClick={() => setView("standings")}>{t("player.standings")}</button>
                <button type="button" onClick={() => setView("questions")}>{t("player.questions")}</button>
              </div>
              <TaskStatement task={selectedTask} />
              <div className="player-solve-side">
                <SubmitBox api={api} contestId={contest.id} task={selectedTask} onSubmitted={() => api<ContestLiveEvent>(`/api/contests/${contest.id}/live-snapshot`).then(applyLive).catch((error) => setFlash({ kind: "error", text: translateApiError(t, error) }))} />
                <article className="player-panel">
                  <h3>{t("player.mySubmissions")}</h3>
                  {taskSubmissions.length ? (
                    <div className="table-wrap">
                      <table className="player-table">
                        <thead>
                          <tr>
                            <th>{t("table.id")}</th>
                            <th>{t("table.lang")}</th>
                            <th>{t("table.verdict")}</th>
                            <th>{t("table.score")}</th>
                            <th>{t("table.created")}</th>
                            <th></th>
                          </tr>
                        </thead>
                        <tbody>
                          {taskSubmissions.map((submission) => (
                            <tr key={submission.id} className={submission.id === selectedSubmissionId ? "selected" : ""}>
                              <td>#{submission.id}</td>
                              <td>{submission.language}</td>
                              <td><span className={verdictClass(submission.verdict)}>{t(`verdict.${submission.verdict}`)}</span></td>
                              <td>{formatScore(submission.score)}</td>
                              <td>{formatDate(submission.created_at, siteTimezone)}</td>
                              <td>
                                <button type="button" className="small" aria-pressed={submission.id === selectedSubmissionId} onClick={() => setSelectedSubmissionId(submission.id)}>
                                  {t("player.viewCode")}
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="muted">{t("task.notSubmitted")}</p>
                  )}
                  <PlayerSubmissionDetail
                    detail={submissionDetail}
                    loading={detailLoading}
                    error={detailError}
                    selected={Boolean(selectedSubmissionId)}
                  />
                </article>
              </div>
            </div>
          ) : view === "standings" ? (
            <div className="player-solve">
              <div className="player-toolbar">
                <button type="button" onClick={() => setView("problems")}>{t("player.backToProblems")}</button>
              </div>
              <ScoreTable contest={contest} me={me} tasks={tasks} rows={scoreboard} frozen={scoreboardFrozen} visibility={scoreboardVisibility} />
            </div>
          ) : view === "questions" ? (
            <div className="player-solve">
              <div className="player-toolbar">
                <button type="button" onClick={() => setView("problems")}>{t("player.backToProblems")}</button>
              </div>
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
                <button type="button" className="active" aria-current="page">{t("player.openProblems")}</button>
                <button type="button" onClick={() => setView("standings")}>{t("player.standings")}</button>
                <button type="button" onClick={() => setView("questions")}>{t("player.questions")}</button>
                <span className="muted">{t("task.solvedCount")}: {tasks.filter((task) => progress[task.id]?.solved).length}/{tasks.length}</span>
              </div>
              {contest.description.trim() && (
                <details className="player-overview">
                  <summary>{t("player.overview")}</summary>
                  <MarkdownContent className="overview-markdown" value={contest.description} />
                </details>
              )}
              {tasks.length ? (
                <div className="table-wrap">
                  <table className="player-table">
                    <thead>
                      <tr>
                        <th></th>
                        <th>{t("table.task")}</th>
                        <th>{t("table.points")}</th>
                        <th>{t("table.verdict")}</th>
                        <th></th>
                      </tr>
                    </thead>
                    <tbody>
                      {tasks.map((task, index) => {
                        const item = progress[task.id];
                        return (
                          <tr key={task.id} className={item?.solved ? "solved" : ""}>
                            <td className="player-letter-cell">{problemLetter(index)}</td>
                            <td>{task.title}</td>
                            <td>{formatScore(item?.bestScore ?? 0)} / {formatScore(task.points)}</td>
                            <td>{item?.solved ? t("task.solved") : item?.attempts ? t("task.attempts", { count: item.attempts }) : t("task.notSubmitted")}</td>
                            <td>
                              <button type="button" onClick={() => openProblem(task.id)}>{t("player.solve")}</button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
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

function ContestTable({
  title,
  contests,
  now,
  siteTimezone,
  t,
  onOpen,
  secondary = false
}: {
  title: string;
  contests: Contest[];
  now: number;
  siteTimezone: string;
  t: (key: string, vars?: Record<string, string | number>) => string;
  onOpen: (contest: Contest) => void;
  secondary?: boolean;
}) {
  return (
    <section className={secondary ? "player-list-section is-secondary" : "player-list-section"}>
      <h3>{title}</h3>
      <div className="table-wrap">
        <table className="player-table">
          <thead>
            <tr>
              <th>{t("table.contest")}</th>
              <th>{t("table.status")}</th>
              <th>{t("table.participation")}</th>
              <th>{t("table.starts")}</th>
              <th>{t("player.remaining")}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {contests.map((item) => (
              <tr key={item.id} className={secondary ? "secondary" : undefined}>
                <td className="player-name">{item.title}</td>
                <td><span className="pill">{t(`status.${item.status}`)}</span></td>
                <td>{t(`common.${item.participation_mode}`)}</td>
                <td className="player-dates">{formatShortRange(item.starts_at, item.ends_at, siteTimezone)}</td>
                <td>{remainingLabel(item, now, t)}</td>
                <td>
                  <button type="button" onClick={() => onOpen(item)}>{t("player.open")}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function PlayerSubmissionDetail({
  detail,
  loading,
  error,
  selected
}: {
  detail: SubmissionDetail | null;
  loading: boolean;
  error: string;
  selected: boolean;
}) {
  const { t } = useI18n();
  if (loading) return <p className="muted">{t("common.loading")}</p>;
  if (error) return <p className="error">{error}</p>;
  if (!selected) return <p className="muted">{t("player.selectSubmission")}</p>;
  if (!detail) return <p className="muted">{t("player.selectSubmission")}</p>;
  return (
    <div className="player-source">
      <h4>{t("submission.source")} #{detail.id}</h4>
      {detail.compile_output ? (
        <>
          <h5>{t("submission.compileOutput")}</h5>
          <pre className="output">{detail.compile_output}</pre>
        </>
      ) : null}
      <pre className="source">{detail.source_code}</pre>
      <h5>{t("submission.testResults")}</h5>
      {detail.results.length ? (
        <div className="table-wrap">
          <table className="player-table">
            <thead>
              <tr>
                <th>{t("table.test")}</th>
                <th>{t("table.verdict")}</th>
                <th>{t("table.time")}</th>
                <th>{t("common.outputError")}</th>
              </tr>
            </thead>
            <tbody>
              {detail.results.map((result, index) => (
                <tr key={result.id}>
                  <td>
                    #{index + 1}
                    <span className="muted"> {result.is_sample ? t("player.sampleTest") : t("player.hiddenTest")}</span>
                  </td>
                  <td><span className={verdictClass(result.verdict)}>{t(`verdict.${result.verdict}`)}</span></td>
                  <td>{result.time_ms} ms</td>
                  <td>{result.is_sample && (result.error || result.output) ? <pre>{result.error || result.output}</pre> : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted">{t("player.noResultsYet")}</p>
      )}
    </div>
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
    <article className="player-panel">
      <div className="player-card-head">
        <h3>{t("title.scoreboard")}</h3>
        {frozen && <span className="pill warn">{t("scoreboard.frozenBadge")}</span>}
      </div>
      {rows.length ? (
        <div className="table-wrap">
          <table className="player-table">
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
                  {row.cells.map((cell) => <td key={cell.task_id}>{formatScoreboardCell(cell)}</td>)}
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

function splitContests(contests: Contest[], now: number) {
  const currentContests: Contest[] = [];
  const finishedContests: Contest[] = [];
  for (const contest of contests) {
    if (isFinishedContest(contest, now)) finishedContests.push(contest);
    else currentContests.push(contest);
  }
  return { currentContests, finishedContests };
}

function isFinishedContest(contest: Contest, now: number) {
  if (contest.status === "finished" || contest.status === "archived") return true;
  const endsAt = parseApiDate(contest.ends_at).getTime();
  return Number.isFinite(endsAt) && now > endsAt;
}

function isOutsideWindow(contest: Contest, now: number) {
  const startsAt = parseApiDate(contest.starts_at).getTime();
  const endsAt = parseApiDate(contest.ends_at).getTime();
  return !Number.isFinite(startsAt) || !Number.isFinite(endsAt) || now < startsAt || now > endsAt;
}

function remainingLabel(contest: Contest, now: number, t: (key: string, vars?: Record<string, string | number>) => string) {
  const startsAt = parseApiDate(contest.starts_at).getTime();
  const endsAt = parseApiDate(contest.ends_at).getTime();
  if (now < startsAt) return t("overview.untilStart", { time: formatDuration(startsAt - now, t) });
  if (now >= endsAt || contest.status === "finished" || contest.status === "archived") return t("overview.ended");
  return formatDuration(endsAt - now, t);
}

function contestClock(contest: Contest, windowState: ParticipantContest | null, now: number, t: (key: string, vars?: Record<string, string | number>) => string) {
  const startsAt = parseApiDate(contest.starts_at).getTime();
  const endsAt = parseApiDate(contest.ends_at).getTime();
  const deadline = windowState?.deadline_at ? parseApiDate(windowState.deadline_at).getTime() : NaN;
  if (now < startsAt) return formatRemainingClock(startsAt - now, t);
  if (Number.isFinite(deadline) && now < deadline) return formatRemainingClock(deadline - now, t);
  if (now < endsAt && contest.status !== "finished") return formatRemainingClock(endsAt - now, t);
  return t("overview.ended");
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

function formatRemainingClock(ms: number, t: (key: string, vars?: Record<string, string | number>) => string) {
  if (ms >= 36 * 3600 * 1000) return formatDuration(ms, t);
  return formatClock(ms);
}

function formatClock(ms: number) {
  const totalSeconds = Math.max(0, Math.ceil(ms / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return [hours, minutes, seconds].map((part) => String(part).padStart(2, "0")).join(":");
}

function formatShortRange(startsAt: string, endsAt: string, siteTimezone: string) {
  return `${formatDate(startsAt, siteTimezone)} – ${formatDate(endsAt, siteTimezone)}`;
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
  return String.fromCharCode(65 + (index % 26));
}
