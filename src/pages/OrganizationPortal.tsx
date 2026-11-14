import React, { useMemo, useState } from "react";
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  BarChart3,
  Bell,
  Briefcase,
  Building2,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  ClipboardList,
  FileText,
  Filter,
  LayoutDashboard,
  LogOut,
  Moon,
  Plus,
  Search,
  Settings,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Users,
  Video,
} from "lucide-react";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { useTheme } from "../context/ThemeContext";
import {
  generateCandidateReport,
} from "../lib/org/candidate-intelligence";
import {
  generateInterviewCalibrationData,
  generateXRayEvidence,
} from "../lib/org/interview-xray-engine";
import { orgStore } from "../lib/org/org-store";
import type {
  ApplicationStatus,
  FormField,
  FormFieldType,
  HiringStage,
  Job,
  JobStatus,
} from "../lib/org/types";

const navigation = [
  { path: "/org/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { path: "/org/jobs", label: "Jobs", icon: Briefcase },
  { path: "/org/interviews", label: "Interviews", icon: Video },
  { path: "/org/candidates", label: "Candidates", icon: Users },
  { path: "/org/applications", label: "Applications", icon: FileText },
  { path: "/org/reports", label: "Reports", icon: BarChart3 },
  { path: "/org/settings", label: "Organization Settings", icon: Settings },
];

const stageLabels: Record<HiringStage, string> = {
  applied: "Applied",
  in_review: "In review",
  interview_scheduled: "Interview scheduled",
  interview_completed: "Interview completed",
  shortlisted: "Shortlisted",
  rejected: "Rejected",
  hired: "Hired",
};

const applicationLabels: Record<ApplicationStatus, string> = {
  applied: "Applied",
  cv_filtering: "CV filtering",
  cv_passed: "CV passed",
  cv_rejected: "CV rejected",
  interview_queued: "Interview queued",
  interview_completed: "Interview completed",
};

function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
}

function statusClass(status: string) {
  if (["active", "shortlisted", "hired", "cv_passed", "completed"].includes(status)) {
    return "org-chip org-chip-emerald";
  }
  if (["interview_scheduled", "interview_queued", "upcoming"].includes(status)) {
    return "org-chip org-chip-blue";
  }
  if (["draft", "in_review", "cv_filtering"].includes(status)) {
    return "org-chip org-chip-amber";
  }
  if (["rejected", "closed", "cv_rejected"].includes(status)) {
    return "org-chip org-chip-negative";
  }
  return "org-chip org-chip-neutral";
}

function PageHeading({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <header className="org-page-head">
      <div>
        <h1>{title}</h1>
        <p className="sub">{description}</p>
      </div>
      {action && <div className="head-actions">{action}</div>}
    </header>
  );
}

function EmptyState({ message }: { message: string }) {
  return <div className="org-card org-card-pad org-empty-state">{message}</div>;
}

export const OrganizationPortal: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const { theme, toggleTheme } = useTheme();
  const [refresh, setRefresh] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [showCandidateForm, setShowCandidateForm] = useState(false);
  const [scoring, setScoring] = useState(false);
  const [error, setError] = useState("");

  const jobs = orgStore.getJobs();
  const candidates = orgStore.getCandidates();
  const applications = orgStore.getApplications();
  const pathname = location.pathname.replace(/\/+$/, "") || "/org/dashboard";
  const route = pathname.split("/").filter(Boolean);
  const orgName = useMemo(() => {
    try {
      const profile = JSON.parse(sessionStorage.getItem("commioProfile") || "{}") as {
        orgName?: string;
      };
      return profile.orgName?.trim() || "Acme Corp";
    } catch {
      return "Acme Corp";
    }
  }, []);
  const bump = () => setRefresh((value) => value + 1);

  if (pathname === "/org") return <Navigate to="/org/dashboard" replace />;
  if (pathname === "/org-dashboard") return <Navigate to="/org/dashboard" replace />;

  const isActive = (path: string) =>
    pathname === path || (path !== "/org/dashboard" && pathname.startsWith(`${path}/`));

  const signOut = () => {
    sessionStorage.removeItem("commioUser");
    sessionStorage.removeItem("commioProfile");
    navigate("/signin");
  };

  const launchCandidateInterview = (candidateId: string, customJobId?: string) => {
    const candidate = orgStore.getCandidates().find((item) => item.id === candidateId);
    if (!candidate) {
      navigate(`/org/interviews/start${candidateId ? `?candidateId=${encodeURIComponent(candidateId)}` : ""}`);
      return;
    }
    const job =
      orgStore.getJobById(customJobId || candidate.jobId) ||
      orgStore.getJobs().find((j) => j.title === candidate.jobTitle) ||
      orgStore.getJobs()[0];

    const sessionId = `org-session-${candidate.id}-${Date.now()}`;
    const cvText = candidate.cvSummary?.trim() || `Candidate Profile for ${candidate.name}, applying for ${candidate.jobTitle}.`;
    const jobDesc = job?.description?.trim() || `${job?.title || candidate.jobTitle} position at ${orgName}.`;

    try {
      sessionStorage.setItem(
        "commio.org.live-session",
        JSON.stringify({
          sessionId,
          company: orgName,
          organization: true,
          candidate: {
            id: candidate.id,
            name: candidate.name,
            cv_text: cvText,
          },
          job: {
            id: job?.id || "job-1",
            title: job?.title || candidate.jobTitle,
            description: jobDesc,
            evaluationCriteria: job?.evaluationCriteria || [],
          },
          config: {
            interviewType: "mixed",
            questionCount: 8,
            difficulty: "intermediate",
          },
        })
      );
    } catch (err) {
      console.error("Failed to store live session:", err);
    }

    orgStore.startInterview(candidate.id);
    orgStore.updateCandidateStage(candidate.id, "interview_scheduled");
    bump();
    navigate(`/live-session?sessionId=${encodeURIComponent(sessionId)}`);
  };

  const shell = (content: React.ReactNode) => (
    <div className="org-app">
      <aside className="org-sidebar">
        <div className="org-brand-header">
          <Link className="org-brand" to="/org/dashboard" aria-label="Commio organization home">
            <img src="/logo.png" alt="Commio" />
            <span className="org-brand-badge">Organization</span>
          </Link>
        </div>
        <div className="org-switcher">
          <div className="org-switcher-card">
            <div className="org-switcher-icon"><Building2 /></div>
            <div className="org-switcher-name">
              <strong>{orgName}</strong>
              <span>Organization hiring hub</span>
            </div>
          </div>
        </div>
        <nav className="org-nav" aria-label="Organization navigation">
          <div className="org-nav-section">Hiring workflow</div>
          <div className="org-nav-links">
            {navigation.map(({ path, label, icon: Icon }) => (
              <Link
                key={path}
                to={path}
                className={`org-nav-item${isActive(path) ? " active" : ""}`}
                aria-current={isActive(path) ? "page" : undefined}
              >
                <Icon aria-hidden="true" />
                <span>{label}</span>
              </Link>
            ))}
          </div>
        </nav>
        <div className="org-account-switcher">
          <Link className="org-switch-practice" to="/dashboard">
            <span className="left"><ArrowLeft /><span>Switch to practice mode</span></span>
            <span className="tag">Personal</span>
          </Link>
          <button className="org-signout" type="button" onClick={signOut}>
            <LogOut /><span>Sign out</span>
          </button>
        </div>
      </aside>

      <div className="org-main">
        <header className="org-topbar">
          <div className="org-crumbs">
            Organization account <span className="sep">/</span> {orgName}
          </div>
          <div className="org-topbar-actions">
            <div className="org-search">
              <Search aria-hidden="true" />
              <input
                aria-label="Search candidates and jobs"
                placeholder="Search candidates, jobs…"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
            <button
              className="org-icon-btn"
              type="button"
              aria-label={`Switch to ${theme === "Dark" ? "light" : "dark"} theme`}
              onClick={toggleTheme}
            >
              {theme === "Dark" ? <Sun /> : <Moon />}
            </button>
            <button className="org-icon-btn" type="button" aria-label="Notifications">
              <Bell />
            </button>
            <div className="org-avatar" title="Organization account">RC</div>
          </div>
        </header>
        <main className="org-content">
          {error && (
            <div className="org-alert" role="alert">
              <CircleHelp size={16} /> {error}
              <button type="button" onClick={() => setError("")} aria-label="Dismiss error">×</button>
            </div>
          )}
          {content}
        </main>
      </div>
    </div>
  );

  const page = route[1] || "dashboard";
  const jobId = route[2];
  const candidateId = route[2];
  const applicationId = route[2];

  if (page === "dashboard") {
    const metrics = orgStore.getMetrics();
    const activeJobs = jobs.filter((job) => job.status === "active").slice(0, 4);
    const activities = orgStore.getRecentActivities().slice(0, 6);
    return shell(
      <div className="org-page" key={refresh}>
        <PageHeading
          title={`Good afternoon${orgName ? `, ${orgName}` : ""} 👋`}
          description="Here is what is happening with your organization's hiring pipeline today."
          action={
            <Link className="org-btn org-btn-primary" to="/org/jobs/new">
              <Plus /> Create new job
            </Link>
          }
        />
        <section>
          <div className="org-section-head"><h2>Hiring overview</h2></div>
          <div className="org-metrics">
            <Metric label="Active jobs" value={metrics.activeJobsCount} detail={metrics.activeJobsGrowth} icon={<Briefcase />} tone="teal" />
            <Metric label="Candidates" value={metrics.totalCandidatesCount} detail={metrics.totalCandidatesGrowth} icon={<Users />} tone="blue" />
            <Metric label="Interviews" value={metrics.totalInterviewsCount} detail={`${metrics.pendingInterviewsCount} pending`} icon={<Video />} tone="purple" />
          </div>
        </section>
        <section>
          <div className="org-section-head">
            <h2>Active hiring</h2>
            <Link className="org-link" to="/org/jobs">View all jobs <ArrowRight /></Link>
          </div>
          {activeJobs.length ? (
            <div className="org-dashboard-jobs">
              {activeJobs.map((job) => (
                <article className="org-card org-dashboard-job" key={job.id}>
                  <div className="org-entity-title-row">
                    <h3 className="org-entity-title">{job.title}</h3>
                    <span className={statusClass(job.status)}>{job.status}</span>
                  </div>
                  <p className="org-entity-meta">{job.department} · {job.location}</p>
                  <div className="dashboard-job-stats">
                    <span><strong>{job.stats.candidatesCount}</strong> candidates</span>
                    <span><strong>{job.stats.interviewsCount}</strong> interviews</span>
                    <span><strong>{job.stats.shortlistedCount}</strong> shortlisted</span>
                  </div>
                  <Link className="org-link" to={`/org/jobs/${job.id}`}>Manage job <ArrowRight /></Link>
                </article>
              ))}
            </div>
          ) : <EmptyState message="No active jobs yet. Create a job posting to start building your hiring pipeline." />}
        </section>
        <section>
          <div className="org-section-head"><h2>Recent activity</h2></div>
          <div className="org-card org-activity-list">
            {activities.map((activity) => (
              <div className="org-activity-item" key={activity.id}>
                <div className="org-activity-left">
                  <div className="org-activity-avatar">{initials(activity.candidateName)}</div>
                  <div>
                    <p className="org-activity-name">{activity.candidateName}</p>
                    <p className="org-activity-role">{activity.action}{activity.jobTitle ? ` · ${activity.jobTitle}` : ""}</p>
                  </div>
                </div>
                <span className="org-activity-time">{activity.timeAgo}</span>
              </div>
            ))}
          </div>
        </section>
      </div>,
    );
  }

  if (page === "jobs" && route.length === 2) {
    const filteredJobs = jobs.filter((job) => {
      const query = search.toLowerCase();
      return (
        (!query || `${job.title} ${job.department}`.toLowerCase().includes(query)) &&
        (statusFilter === "all" || job.status === statusFilter)
      );
    });
    return shell(
      <div className="org-page" key={refresh}>
        <PageHeading
          title="Jobs & hiring pipelines"
          description="Define roles, configure AI evaluation criteria, and manage candidate pipelines."
          action={<Link className="org-btn org-btn-primary" to="/org/jobs/new"><Plus /> Create job</Link>}
        />
        <div className="org-toolbar">
          <div className="org-filter-group">
            <Filter size={15} />
            {(["all", "active", "draft", "closed"] as const).map((filter) => (
              <button
                key={filter}
                type="button"
                className={`org-filter-pill${statusFilter === filter ? " active" : ""}`}
                onClick={() => setStatusFilter(filter)}
              >{filter}</button>
            ))}
          </div>
        </div>
        {filteredJobs.length ? (
          <div className="org-list">
            {filteredJobs.map((job) => <JobCard job={job} key={job.id} />)}
          </div>
        ) : <EmptyState message="No jobs match your filters." />}
      </div>,
    );
  }

  if (page === "jobs" && jobId === "new") {
    return shell(<NewJobForm onCreated={(job) => navigate(`/org/jobs/${job.id}`)} />);
  }

  if (page === "jobs" && jobId) {
    const job = orgStore.getJobById(jobId);
    if (!job) return shell(<EmptyState message="Job not found." />);
    if (route[3] === "applications" || route[3] === "application-form" || route[3] === "compare") {
      return shell(<JobSubpage job={job} mode={route[3]} onChange={bump} />);
    }
    return shell(<JobDetails job={job} onChange={bump} onStartInterview={launchCandidateInterview} />);
  }

  if (page === "candidates" && candidateId && route[3] === "report") {
    const candidate = candidates.find((item) => item.id === candidateId);
    if (!candidate) return shell(<EmptyState message="Candidate not found." />);
    return shell(<CandidateReport candidateId={candidate.id} onStartInterview={launchCandidateInterview} />);
  }

  if (page === "candidates") {
    const filteredCandidates = candidates.filter((candidate) => {
      const query = search.toLowerCase();
      const queryMatches = !query || `${candidate.name} ${candidate.jobTitle} ${candidate.email}`.toLowerCase().includes(query);
      return queryMatches && (statusFilter === "all" || candidate.stage === statusFilter);
    });
    return shell(
      <div className="org-page candidate-directory" key={refresh}>
        <PageHeading
          title="Candidate directory"
          description="Review applicant CVs, manage hiring stages, and track candidate interview evaluations."
          action={<button className="org-btn org-btn-primary" type="button" onClick={() => setShowCandidateForm(true)}><Plus /> Add candidate</button>}
        />
        <div className="org-toolbar">
          <div className="org-filter-group">
            {(["all", "shortlisted", "in_review", "rejected"] as const).map((filter) => (
              <button
                key={filter}
                className={`org-filter-pill${statusFilter === filter ? " active" : ""}`}
                type="button"
                onClick={() => setStatusFilter(filter)}
              >{filter === "all" ? `All candidates (${candidates.length})` : filter.replace("_", " ")}</button>
            ))}
          </div>
        </div>
        <div className="org-card org-table-wrap">
          <table className="org-table">
            <thead><tr><th>Candidate</th><th>Role</th><th>Applied</th><th>AI match</th><th>Stage</th><th>Actions</th></tr></thead>
            <tbody>
              {filteredCandidates.map((candidate) => (
                <tr key={candidate.id}>
                  <td><div className="org-candidate-cell"><span className="org-cand-avatar">{initials(candidate.name)}</span><span><span className="cell-name">{candidate.name}</span><span className="cell-sub">{candidate.email}</span></span></div></td>
                  <td>{candidate.jobTitle}</td>
                  <td>{candidate.appliedDate}</td>
                  <td><strong>{candidate.matchPercentage ?? "—"}%</strong></td>
                  <td>
                    <select
                      className="org-select org-stage-select"
                      aria-label={`Stage for ${candidate.name}`}
                      value={candidate.stage}
                      onChange={(event) => {
                        orgStore.updateCandidateStage(candidate.id, event.target.value as HiringStage);
                        bump();
                      }}
                    >
                      {Object.entries(stageLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
                    </select>
                  </td>
                  <td>
                    <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                      <button
                        type="button"
                        className="org-btn org-btn-primary org-btn-xs"
                        onClick={() => launchCandidateInterview(candidate.id)}
                        title="Start or resume live interview"
                      >
                        <Video size={13} />
                        <span>Interview</span>
                      </button>
                      <Link className="org-btn org-btn-secondary org-btn-xs" to={`/org/candidates/${candidate.id}/report`}>
                        View report <ChevronRight size={13} />
                      </Link>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!filteredCandidates.length && <div className="org-table-empty">No candidates match your filters.</div>}
        </div>
        {showCandidateForm && <AddCandidateModal jobs={jobs} onClose={() => setShowCandidateForm(false)} onCreated={bump} />}
      </div>,
    );
  }

  if (page === "applications" && applicationId) {
    const application = orgStore.getApplicationById(applicationId);
    if (!application) return shell(<EmptyState message="Application not found." />);
    return shell(<ApplicationDetails application={application} onChange={bump} />);
  }

  if (page === "applications") {
    const filteredApplications = applications.filter((application) => {
      const query = search.toLowerCase();
      return (
        (!query || `${application.candidateName} ${application.candidateEmail} ${application.jobTitle}`.toLowerCase().includes(query)) &&
        (statusFilter === "all" || application.status === statusFilter)
      );
    });
    const needsScoring = applications.some((application) => application.status === "applied" && application.cvText);
    const runScoring = async () => {
      setScoring(true);
      setError("");
      try {
        const jobIds = [...new Set(applications.map((application) => application.jobId))];
        for (const id of jobIds) await orgStore.runCvFilterAll(id);
        bump();
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "CV scoring could not be completed.");
      } finally {
        setScoring(false);
      }
    };
    return shell(
      <div className="org-page" key={refresh}>
        <PageHeading
          title="Applications pipeline"
          description="Review applications across your organization, run AI CV scoring, and promote candidates to interviews."
          action={needsScoring ? <button type="button" className="org-btn org-btn-primary" disabled={scoring} onClick={runScoring}><Sparkles />{scoring ? "Scoring…" : "Run CV filter"}</button> : undefined}
        />
        <div className="org-toolbar">
          <div className="org-filter-group">
            {(["all", "applied", "cv_passed", "cv_rejected", "interview_queued"] as const).map((filter) => (
              <button type="button" className={`org-filter-pill${statusFilter === filter ? " active" : ""}`} key={filter} onClick={() => setStatusFilter(filter)}>
                {filter === "all" ? "All applications" : applicationLabels[filter]}
              </button>
            ))}
          </div>
        </div>
        <div className="org-card org-table-wrap">
          <table className="org-table">
            <thead><tr><th>Candidate</th><th>Job</th><th>Applied</th><th>AI CV score</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>
              {filteredApplications.map((application) => (
                <tr key={application.id}>
                  <td><span className="cell-name">{application.candidateName}</span><span className="cell-sub">{application.candidateEmail}</span></td>
                  <td>{application.jobTitle}</td>
                  <td>{application.appliedDate}</td>
                  <td>{application.cvFilterResult?.compatibilityScore ?? "Not scored"}</td>
                  <td><span className={statusClass(application.status)}>{applicationLabels[application.status]}</span></td>
                  <td><Link className="org-btn org-btn-secondary org-btn-xs" to={`/org/applications/${application.id}`}>Review <ChevronRight /></Link></td>
                </tr>
              ))}
            </tbody>
          </table>
          {!filteredApplications.length && <div className="org-table-empty">No applications match your filters.</div>}
        </div>
      </div>,
    );
  }

  if (page === "interviews" && route[2] === "calibration") {
    return shell(<CalibrationPage />);
  }

  if (page === "interviews" && route[2] === "start") {
    return shell(<StartInterview company={orgName} onStarted={(id) => navigate(`/live-session?sessionId=${encodeURIComponent(id)}`)} />);
  }

  if (page === "interviews" && route[2]) {
    const candidateKey = new URLSearchParams(location.search).get("candidate");
    const candidate = candidates.find((item) => item.id === candidateKey) || candidates[0];
    return candidate ? shell(<CandidateReport candidateId={candidate.id} title="Interview intelligence report" onStartInterview={launchCandidateInterview} />) : shell(<EmptyState message="Candidate not found." />);
  }

  if (page === "interviews") {
    return shell(<InterviewsPage onChange={bump} onStartInterview={launchCandidateInterview} />);
  }

  if (page === "reports") return shell(<ReportsPage />);
  if (page === "settings") return shell(<SettingsPage />);

  return shell(<EmptyState message="This organization page could not be found." />);
};

function Metric({
  label,
  value,
  detail,
  icon,
  tone,
}: {
  label: string;
  value: number;
  detail: string;
  icon: React.ReactNode;
  tone: string;
}) {
  return (
    <article className="org-card org-metric">
      <div className="org-metric-top">
        <span className="org-metric-label">{label}</span>
        <span className={`org-metric-icon ${tone}`}>{icon}</span>
      </div>
      <div className="org-metric-value-row">
        <strong className="org-metric-value">{value}</strong>
        <span className="org-chip org-chip-primary">{detail}</span>
      </div>
    </article>
  );
}

function JobCard({ job }: { job: Job }) {
  return (
    <article className="org-card org-entity-card row">
      <div className="org-entity-main">
        <div className="org-entity-title-row">
          <h2 className="org-entity-title">{job.title}</h2>
          <span className={statusClass(job.status)}>{job.status}</span>
        </div>
        <p className="org-entity-meta">{job.department} · {job.location} · {job.type}</p>
        <p className="org-entity-desc">{job.description}</p>
      </div>
      <div className="org-entity-stats">
        <div className="org-stat"><span className="stat-label"><Users /> Candidates</span><span className="stat-value">{job.stats.candidatesCount}</span></div>
        <div className="org-stat"><span className="stat-label"><Video /> Interviews</span><span className="stat-value">{job.stats.interviewsCount}</span></div>
        <div className="org-stat"><span className="stat-label"><CheckCircle2 /> Shortlisted</span><span className="stat-value">{job.stats.shortlistedCount}</span></div>
      </div>
      <div className="org-entity-actions"><Link className="org-btn org-btn-secondary" to={`/org/jobs/${job.id}`}>Job details <ArrowRight /></Link></div>
    </article>
  );
}

function NewJobForm({ onCreated }: { onCreated: (job: Job) => void }) {
  const [title, setTitle] = useState("");
  const [department, setDepartment] = useState("");
  const [location, setLocation] = useState("");
  const [type, setType] = useState<Job["type"]>("Full-time");
  const [description, setDescription] = useState("");
  const [requirements, setRequirements] = useState("");
  const [status, setStatus] = useState<JobStatus>("active");
  const [formError, setFormError] = useState("");

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!title.trim() || !description.trim()) {
      setFormError("Add a job title and description before saving.");
      return;
    }
    const job = orgStore.createJob({
      title: title.trim(),
      department: department.trim() || "General",
      location: location.trim() || "Remote",
      type,
      status,
      description: description.trim(),
      requirements: requirements.split("\n").map((item) => item.trim()).filter(Boolean),
      evaluationCriteria: [
        { name: "Role expertise", weight: 40, description: "Role-specific knowledge and experience." },
        { name: "Problem solving", weight: 30, description: "Reasoning and structured problem solving." },
        { name: "Communication", weight: 30, description: "Clarity, collaboration, and communication." },
      ],
    });
    onCreated(job);
  };

  return (
    <div className="org-page org-form-page">
      <button className="org-back" type="button" onClick={() => window.history.back()}><ArrowLeft /> Back to jobs</button>
      <PageHeading title="Create new job posting" description="Define the role and its AI-assisted candidate evaluation rubric." />
      <form className="org-page" onSubmit={submit}>
        <section className="org-card org-form-section">
          <h2 className="org-form-section-title"><Briefcase /> Role information</h2>
          <div className="org-form-grid cols-2">
            <Field label="Job title *"><input className="org-input" required value={title} onChange={(event) => setTitle(event.target.value)} /></Field>
            <Field label="Department"><input className="org-input" value={department} onChange={(event) => setDepartment(event.target.value)} /></Field>
            <Field label="Location"><input className="org-input" value={location} onChange={(event) => setLocation(event.target.value)} /></Field>
            <Field label="Employment type"><select className="org-select" value={type} onChange={(event) => setType(event.target.value as Job["type"])}><option>Full-time</option><option>Part-time</option><option>Contract</option><option>Remote</option></select></Field>
            <Field label="Job status"><select className="org-select" value={status} onChange={(event) => setStatus(event.target.value as JobStatus)}><option value="active">Active</option><option value="draft">Draft</option></select></Field>
            <Field label="Requirements (one per line)"><textarea className="org-textarea" value={requirements} onChange={(event) => setRequirements(event.target.value)} /></Field>
            <div className="org-field full"><label htmlFor="job-description">Job description *</label><textarea id="job-description" className="org-textarea" rows={5} required value={description} onChange={(event) => setDescription(event.target.value)} /></div>
          </div>
          {formError && <p className="org-form-error" role="alert">{formError}</p>}
          <div className="org-modal-actions"><Link className="org-btn org-btn-ghost" to="/org/jobs">Cancel</Link><button className="org-btn org-btn-primary" type="submit"><CheckCircle2 /> Save job</button></div>
        </section>
        <section className="org-card org-form-section">
          <h2 className="org-form-section-title"><Sparkles /> AI evaluation criteria</h2>
          <p className="org-form-section-desc">Commio uses these criteria to organize the interview evaluation for this role.</p>
          <div className="org-criteria-list">
            <div className="org-criteria-row"><strong>Role expertise</strong><span>40%</span><span>Role-specific knowledge and experience</span></div>
            <div className="org-criteria-row"><strong>Problem solving</strong><span>30%</span><span>Reasoning and structured problem solving</span></div>
            <div className="org-criteria-row"><strong>Communication</strong><span>30%</span><span>Clarity, collaboration, and communication</span></div>
          </div>
        </section>
      </form>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="org-field"><label>{label}</label>{children}</div>;
}

function JobDetails({
  job,
  onChange,
  onStartInterview,
}: {
  job: Job;
  onChange: () => void;
  onStartInterview?: (id: string) => void;
}) {
  const [activeTab, setActiveTab] = useState<"overview" | "candidates" | "interview_setup" | "evaluation" | "analytics">("overview");
  const candidates = orgStore.getCandidates(job.id);
  const applications = orgStore.getApplications(job.id);
  return (
    <div className="org-page">
      <Link className="org-back" to="/org/jobs"><ArrowLeft /> Back to jobs</Link>
      <PageHeading
        title={job.title}
        description={`${job.department} · ${job.location} · ${job.type} · Created ${job.createdAt}`}
        action={<><Link className="org-btn org-btn-secondary" to={`/org/jobs/${job.id}/compare`}><Users /> Compare candidates</Link><Link className="org-btn org-btn-primary" to="/org/candidates"><Plus /> Add candidate</Link></>}
      />
      <nav className="org-tabs" aria-label="Job details">
        {(["overview", "candidates", "interview_setup", "evaluation", "analytics"] as const).map((tab) => <button type="button" key={tab} className={`org-tab${activeTab === tab ? " active" : ""}`} onClick={() => setActiveTab(tab)}>{tab === "interview_setup" ? "Interview setup" : tab[0].toUpperCase() + tab.slice(1)}</button>)}
        <Link className="org-tab" to={`/org/jobs/${job.id}/applications`}>Applications ({applications.length})</Link>
        <Link className="org-tab" to={`/org/jobs/${job.id}/application-form`}>Application form</Link>
      </nav>
      {activeTab === "overview" && (
        <div className="org-detail-grid">
          <div className="org-card org-card-pad">
            <h2 className="org-panel-title">Job description</h2><p className="org-detail-copy">{job.description}</p>
            <h2 className="org-panel-title">Key requirements</h2>
            <ul className="org-requirements">{job.requirements.map((requirement) => <li key={requirement}><CheckCircle2 />{requirement}</li>)}</ul>
          </div>
          <div className="org-card org-card-pad">
            <h2 className="org-panel-title">Pipeline snapshot</h2>
            <div className="org-detail-stat"><span>Total candidates</span><strong>{job.stats.candidatesCount}</strong></div>
            <div className="org-detail-stat"><span>Interviews conducted</span><strong>{job.stats.interviewsCount}</strong></div>
            <div className="org-detail-stat"><span>Shortlisted</span><strong>{job.stats.shortlistedCount}</strong></div>
            <div className="org-detail-stat"><span>Applications</span><strong>{applications.length}</strong></div>
          </div>
        </div>
      )}
      {activeTab === "candidates" && (
        <CandidateTable candidates={candidates} onChange={onChange} onStartInterview={onStartInterview} />
      )}
      {activeTab === "interview_setup" && (
        <section className="org-card org-form-section">
          <h2 className="org-form-section-title"><Video /> Interview setup</h2>
          <p className="org-form-section-desc">Start an AI interview with this role’s description, evaluation rubric, and a selected candidate’s CV context.</p>
          <ul className="org-requirements">{job.evaluationCriteria.map((criterion) => <li key={criterion.name}><CheckCircle2 /><span><strong>{criterion.name}</strong> · {criterion.weight}% — {criterion.description}</span></li>)}</ul>
          <Link className="org-btn org-btn-primary" to={`/org/interviews/start?jobId=${encodeURIComponent(job.id)}`}><Video /> Configure interview</Link>
        </section>
      )}
      {activeTab === "evaluation" && (
        <div className="org-card org-table-wrap"><table className="org-table"><thead><tr><th>Criterion</th><th>Weight</th><th>Description</th></tr></thead><tbody>{job.evaluationCriteria.map((criterion) => <tr key={criterion.name}><td className="cell-name">{criterion.name}</td><td>{criterion.weight}%</td><td>{criterion.description}</td></tr>)}</tbody></table></div>
      )}
      {activeTab === "analytics" && <AnalyticsFunnel candidates={candidates} />}
    </div>
  );
}

function CandidateTable({
  candidates,
  onChange,
  onStartInterview,
}: {
  candidates: ReturnType<typeof orgStore.getCandidates>;
  onChange: () => void;
  onStartInterview?: (id: string) => void;
}) {
  return (
    <div className="org-card org-table-wrap">
      <table className="org-table"><thead><tr><th>Candidate</th><th>Stage</th><th>Applied</th><th>Match</th><th>Actions</th></tr></thead><tbody>
        {candidates.map((candidate) => (
          <tr key={candidate.id}>
            <td><span className="cell-name">{candidate.name}</span><span className="cell-sub">{candidate.email}</span></td>
            <td><select className="org-select org-stage-select" value={candidate.stage} aria-label={`Stage for ${candidate.name}`} onChange={(event) => { orgStore.updateCandidateStage(candidate.id, event.target.value as HiringStage); onChange(); }}>{Object.entries(stageLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></td>
            <td>{candidate.appliedDate}</td>
            <td>{candidate.matchPercentage ?? "—"}%</td>
            <td>
              <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                {onStartInterview && (
                  <button
                    type="button"
                    className="org-btn org-btn-primary org-btn-xs"
                    onClick={() => onStartInterview(candidate.id)}
                    title="Start or resume interview"
                  >
                    <Video size={13} /> Interview
                  </button>
                )}
                <Link className="org-link" to={`/org/candidates/${candidate.id}/report`}>
                  Report <ArrowRight size={13} />
                </Link>
              </div>
            </td>
          </tr>
        ))}
      </tbody></table>
      {!candidates.length && <div className="org-table-empty">No candidates are assigned to this job.</div>}
    </div>
  );
}

function JobSubpage({ job, mode, onChange }: { job: Job; mode: string; onChange: () => void }) {
  const apps = orgStore.getApplications(job.id);
  if (mode === "applications") {
    return <div className="org-page"><Link className="org-back" to={`/org/jobs/${job.id}`}><ArrowLeft /> Back to job</Link><PageHeading title={`${job.title} applications`} description="Review applications and run the CV compatibility filter for this role." action={<button className="org-btn org-btn-primary" type="button" onClick={async () => { await orgStore.runCvFilterAll(job.id); onChange(); }}> <Sparkles /> Run CV filter</button>} /><ApplicationTable applications={apps} onChange={onChange} /></div>;
  }
  if (mode === "compare") {
    const sortedCandidates = orgStore.getCandidates(job.id).sort((a, b) => (b.score ?? b.matchPercentage ?? 0) - (a.score ?? a.matchPercentage ?? 0));
    return <CandidateComparison job={job} candidates={sortedCandidates.slice(0, 3)} />;
  }
  return <ApplicationFormBuilder job={job} />;
}

const defaultFormFields: FormField[] = [
  { id: "name", label: "Full name", type: "text", required: true, placeholder: "Jane Doe" },
  { id: "email", label: "Email address", type: "email", required: true, placeholder: "jane@example.com" },
  { id: "phone", label: "Phone number", type: "phone", required: false, placeholder: "+20 100 000 0000" },
  { id: "cv", label: "CV / Resume", type: "file", required: true, placeholder: "Upload your CV" },
];

function ApplicationFormBuilder({ job }: { job: Job }) {
  const form = orgStore.getApplicationForm(job.id);
  const [title, setTitle] = useState(form?.title || `${job.title} Application`);
  const [description, setDescription] = useState(form?.description || "");
  const [fields, setFields] = useState<FormField[]>(form?.fields.length ? form.fields : defaultFormFields);
  const [cvFilterThreshold, setCvFilterThreshold] = useState(form?.cvFilterThreshold ?? 65);
  const [interviewPoolSize, setInterviewPoolSize] = useState(form?.interviewPoolSize ?? 4);
  const [published, setPublished] = useState(form?.isPublished ?? false);
  const [notice, setNotice] = useState("");
  const updateField = (index: number, updates: Partial<FormField>) => {
    setFields((current) => current.map((field, currentIndex) => currentIndex === index ? { ...field, ...updates } : field));
  };
  const save = (nextPublished = published) => {
    if (!title.trim()) {
      setNotice("Add a title before saving the application form.");
      return;
    }
    orgStore.upsertApplicationForm({
      jobId: job.id,
      title: title.trim(),
      description: description.trim(),
      fields,
      cvFilterThreshold,
      interviewPoolSize,
      isPublished: nextPublished,
      publishedAt: nextPublished ? form?.publishedAt || new Date().toISOString() : undefined,
    });
    setPublished(nextPublished);
    setNotice(nextPublished ? "Application form published." : "Application form saved.");
  };
  return (
    <div className="org-page">
      <Link className="org-back" to={`/org/jobs/${job.id}`}><ArrowLeft /> Back to job</Link>
      <PageHeading title="Application form setup" description={`Configure the public application form for ${job.title}.`} />
      <section className="org-card org-form-section">
        <h2 className="org-form-section-title"><ClipboardList /> Candidate application form</h2>
        <div className="org-field"><label>Form title</label><input className="org-input" value={title} onChange={(event) => setTitle(event.target.value)} /></div>
        <div className="org-field"><label>Introduction</label><textarea className="org-textarea" value={description} onChange={(event) => setDescription(event.target.value)} /></div>
        <div className="org-section-head"><h3>Application fields</h3><button type="button" className="org-btn org-btn-secondary org-btn-sm" onClick={() => setFields((current) => [...current, { id: `field-${Date.now()}`, label: "New field", type: "text", required: false }])}><Plus /> Add field</button></div>
        <div className="org-form-grid">
          {fields.map((field, index) => (
            <div className="org-criteria-row org-application-field" key={field.id}>
              <div className="org-criteria-inputs">
                <input className="org-input" aria-label={`Field ${index + 1} label`} value={field.label} onChange={(event) => updateField(index, { label: event.target.value })} />
                <select className="org-select" aria-label={`Field ${index + 1} type`} value={field.type} onChange={(event) => updateField(index, { type: event.target.value as FormFieldType })}>
                  {(["text", "email", "phone", "textarea", "number", "file"] as const).map((type) => <option key={type} value={type}>{type === "textarea" ? "Long text" : type === "file" ? "File upload" : type}</option>)}
                </select>
                <input className="org-input" aria-label={`Field ${index + 1} placeholder`} placeholder="Placeholder" value={field.placeholder || ""} onChange={(event) => updateField(index, { placeholder: event.target.value })} />
              </div>
              <label className="org-required-toggle"><input type="checkbox" checked={field.required} onChange={(event) => updateField(index, { required: event.target.checked })} /> Required</label>
              <button className="org-icon-danger" type="button" aria-label={`Remove ${field.label}`} onClick={() => setFields((current) => current.filter((_, currentIndex) => currentIndex !== index))}>×</button>
            </div>
          ))}
        </div>
        <div className="org-form-grid cols-2">
          <Field label="CV filter threshold"><input className="org-input" type="number" min="0" max="100" value={cvFilterThreshold} onChange={(event) => setCvFilterThreshold(Number(event.target.value))} /></Field>
          <Field label="Interview pool size"><input className="org-input" type="number" min="1" value={interviewPoolSize} onChange={(event) => setInterviewPoolSize(Number(event.target.value))} /></Field>
        </div>
        <div className="org-modal-actions">
          <button type="button" className="org-btn org-btn-secondary" onClick={() => save(published)}>Save settings</button>
          <button type="button" className="org-btn org-btn-primary" onClick={() => save(!published)}>{published ? "Unpublish form" : "Publish form"}</button>
          {published && <Link className="org-btn org-btn-ghost" to={`/join/${job.id}`} target="_blank" rel="noreferrer">Open public form <ArrowRight /></Link>}
        </div>
        {notice && <p className="org-form-section-desc" role="status">{notice}</p>}
        <p className="org-form-section-desc">{published ? "This job's candidate application form is published." : "This form is currently in draft."}</p>
      </section>
    </div>
  );
}

function CandidateComparison({ job, candidates }: { job: Job; candidates: ReturnType<typeof orgStore.getCandidates> }) {
  const comparisons = candidates.map((candidate) => ({
    candidate,
    report: generateCandidateReport(candidate.id),
  }));
  const metrics = [
    { label: "Overall evaluation", value: (report: ReturnType<typeof generateCandidateReport>) => `${report.overallScore} / 100` },
    { label: "CV match", value: (report: ReturnType<typeof generateCandidateReport>) => `${report.cvMatchScore}%` },
    { label: "Technical depth", value: (report: ReturnType<typeof generateCandidateReport>) => `${report.technicalDepthScore}%` },
    { label: "Problem solving", value: (report: ReturnType<typeof generateCandidateReport>) => `${report.problemSolvingScore}%` },
    { label: "Evidence coverage", value: (report: ReturnType<typeof generateCandidateReport>) => `${report.cvEvidenceCoverage}%` },
    { label: "Communication clarity", value: (report: ReturnType<typeof generateCandidateReport>) => `${report.communicationMetrics.deliveryClarity}%` },
    { label: "Recommendation", value: (report: ReturnType<typeof generateCandidateReport>) => report.recommendation },
  ];
  return (
    <div className="org-page">
      <Link className="org-back" to={`/org/jobs/${job.id}`}><ArrowLeft /> Back to job</Link>
      <PageHeading title="Candidate comparison matrix" description={`Side-by-side evaluation for ${job.title}.`} />
      {comparisons.length ? (
        <div className="org-card org-table-wrap">
          <table className="org-table org-compare">
            <thead><tr><th>Evaluation metric</th>{comparisons.map(({ candidate, report }) => <th className="candidate-col" key={candidate.id}><div className="cand-head"><span className="org-cand-avatar">{initials(candidate.name)}</span><span className="cand-name">{candidate.name}</span><span className={statusClass(report.recommendation)}>{report.recommendation}</span></div></th>)}</tr></thead>
            <tbody>{metrics.map((metric) => <tr key={metric.label}><td className="cell-name">{metric.label}</td>{comparisons.map(({ candidate, report }) => <td className="candidate-col" key={candidate.id}>{metric.value(report)}</td>)}</tr>)}</tbody>
            <tfoot><tr><td className="cell-name">Detailed report</td>{comparisons.map(({ candidate }) => <td className="candidate-col" key={candidate.id}><Link className="org-link" to={`/org/candidates/${candidate.id}/report`}>View report <ArrowRight /></Link></td>)}</tr></tfoot>
          </table>
        </div>
      ) : <EmptyState message="Add candidates to this job to compare their evaluations." />}
    </div>
  );
}

function AddCandidateModal({ jobs, onClose, onCreated }: { jobs: Job[]; onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [jobId, setJobId] = useState(jobs[0]?.id || "");
  const [summary, setSummary] = useState("");
  const [cvFileName, setCvFileName] = useState("");
  const [message, setMessage] = useState("");
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const job = jobs.find((item) => item.id === jobId);
    if (!name.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || !job) {
      setMessage("Enter a name, valid email, and select a job.");
      return;
    }
    orgStore.addCandidate({
      name: name.trim(),
      email: email.trim(),
      phone: phone.trim(),
      stage: "in_review",
      jobId: job.id,
      jobTitle: job.title,
      cvFileName: cvFileName || undefined,
      cvSummary: summary.trim() || undefined,
      matchPercentage: undefined,
    });
    onCreated();
    onClose();
  };
  return (
    <div className="org-modal-overlay" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <form className="org-modal" onSubmit={submit} aria-labelledby="candidate-modal-title">
        <div className="org-modal-head"><div><h2 id="candidate-modal-title"><UserPlusIcon /> Add candidate</h2><p className="sub">Add a candidate directly to a hiring pipeline.</p></div><button className="org-modal-close" type="button" aria-label="Close" onClick={onClose}>×</button></div>
        <div className="org-form-grid">
          <Field label="Full name *"><input className="org-input" required value={name} onChange={(event) => setName(event.target.value)} /></Field>
          <Field label="Email *"><input className="org-input" required type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></Field>
          <Field label="Phone"><input className="org-input" value={phone} onChange={(event) => setPhone(event.target.value)} /></Field>
          <Field label="Job"><select className="org-select" value={jobId} onChange={(event) => setJobId(event.target.value)}>{jobs.map((job) => <option key={job.id} value={job.id}>{job.title}</option>)}</select></Field>
          <Field label="CV / resume"><input className="org-input" type="file" accept=".pdf,.doc,.docx,.txt" onChange={(event) => setCvFileName(event.target.files?.[0]?.name || "")} /></Field>
          <div className="org-field"><label>CV summary / interview context</label><textarea className="org-textarea" value={summary} onChange={(event) => setSummary(event.target.value)} /></div>
        </div>
        {message && <p className="org-form-error" role="alert">{message}</p>}
        <div className="org-modal-actions"><button className="org-btn org-btn-ghost" type="button" onClick={onClose}>Cancel</button><button className="org-btn org-btn-primary" type="submit"><Plus /> Add candidate</button></div>
      </form>
    </div>
  );
}

function UserPlusIcon() {
  return <Users aria-hidden="true" />;
}

function ApplicationTable({ applications, onChange }: { applications: ReturnType<typeof orgStore.getApplications>; onChange: () => void }) {
  return (
    <div className="org-card org-table-wrap"><table className="org-table"><thead><tr><th>Candidate</th><th>Applied</th><th>AI score</th><th>Status</th><th>Action</th></tr></thead><tbody>
      {applications.map((application) => <tr key={application.id}><td><span className="cell-name">{application.candidateName}</span><span className="cell-sub">{application.candidateEmail}</span></td><td>{application.appliedDate}</td><td>{application.cvFilterResult?.compatibilityScore ?? "Not scored"}</td><td><span className={statusClass(application.status)}>{applicationLabels[application.status]}</span></td><td><Link className="org-btn org-btn-secondary org-btn-xs" to={`/org/applications/${application.id}`}>Review <ChevronRight /></Link>{application.status === "cv_passed" && <button className="org-btn org-btn-primary org-btn-xs" type="button" onClick={() => { orgStore.promoteToInterview(application.id); onChange(); }}>Queue interview</button>}</td></tr>)}
    </tbody></table>{!applications.length && <div className="org-table-empty">No applications have been received for this role.</div>}</div>
  );
}

function ApplicationDetails({ application, onChange }: { application: NonNullable<ReturnType<typeof orgStore.getApplicationById>>; onChange: () => void }) {
  const job = orgStore.getJobById(application.jobId);
  return (
    <div className="org-page">
      <Link className="org-back" to="/org/applications"><ArrowLeft /> Back to applications</Link>
      <PageHeading title={application.candidateName} description={`${application.jobTitle} · Applied ${application.appliedDate}`} action={<span className={statusClass(application.status)}>{applicationLabels[application.status]}</span>} />
      <div className="org-detail-grid">
        <section className="org-card org-card-pad">
          <h2 className="org-panel-title">Application details</h2>
          <div className="org-detail-stat"><span>Email</span><strong>{application.candidateEmail}</strong></div>
          <div className="org-detail-stat"><span>Phone</span><strong>{application.candidatePhone || "Not provided"}</strong></div>
          <div className="org-detail-stat"><span>CV</span><strong>{application.cvFileName || "Not provided"}</strong></div>
          <h2 className="org-panel-title">CV content</h2><p className="org-detail-copy">{application.cvText || "No CV text was attached."}</p>
          {Object.entries(application.formResponses).map(([key, value]) => <div className="org-detail-stat" key={key}><span>{key}</span><strong>{value}</strong></div>)}
        </section>
        <section className="org-card org-card-pad">
          <h2 className="org-panel-title">AI CV evaluation</h2>
          <div className="org-score-large">{application.cvFilterResult?.compatibilityScore ?? "—"}<span>/100</span></div>
          {application.cvFilterResult ? <>
            <p><span className={statusClass(application.cvFilterResult.recommendation)}>{application.cvFilterResult.recommendation}</span></p>
            <h3 className="org-panel-title">Strengths</h3><ul className="org-requirements">{application.cvFilterResult.strengths.map((item) => <li key={item}><CheckCircle2 />{item}</li>)}</ul>
            <h3 className="org-panel-title">Gaps</h3><ul className="org-requirements">{application.cvFilterResult.gaps.map((item) => <li key={item}><CircleHelp />{item}</li>)}</ul>
          </> : <p className="org-form-section-desc">Run the CV filter to score this application against the job requirements.</p>}
          <div className="org-modal-actions">
            <button className="org-btn org-btn-secondary" type="button" disabled={!application.cvText || !job} onClick={async () => { if (job) { await orgStore.runCvFilter(application.id); onChange(); } }}><Sparkles /> Run CV filter</button>
            {application.cvFilterResult?.recommendation !== "reject" && <button className="org-btn org-btn-primary" type="button" onClick={() => { orgStore.promoteToInterview(application.id); onChange(); }}>Queue interview</button>}
          </div>
        </section>
      </div>
    </div>
  );
}

function InterviewsPage({
  onChange: _onChange,
  onStartInterview,
}: {
  onChange: () => void;
  onStartInterview: (candidateId: string, jobId?: string) => void;
}) {
  const [tab, setTab] = useState("all");
  const candidateList = orgStore.getCandidates();
  const baseInterviews = [
    { id: "int-1", candidateName: "Ahmed Mohamed", candidateId: "cand-1", jobTitle: "AI Engineer", status: "completed", date: "2026-10-05", time: "14:00", score: 92 },
    { id: "int-2", candidateName: "Sarah Ali", candidateId: "cand-2", jobTitle: "AI Engineer", status: "upcoming", date: "2026-10-06", time: "11:00", score: undefined },
    { id: "int-3", candidateName: "Omar Hassan", candidateId: "cand-3", jobTitle: "AI Engineer", status: "completed", date: "2026-10-04", time: "16:00", score: 95 },
    { id: "int-4", candidateName: "Nour El-Din", candidateId: "cand-4", jobTitle: "ML Engineer", status: "in_progress", date: "Today", time: "Live now", score: undefined },
  ];
  const dynamicInterviews = candidateList
    .filter((c) => !baseInterviews.some((b) => b.candidateId === c.id) && ["interview_scheduled", "in_review", "shortlisted"].includes(c.stage))
    .map((c) => ({
      id: `int-${c.id}`,
      candidateName: c.name,
      candidateId: c.id,
      jobTitle: c.jobTitle,
      status: "upcoming",
      date: c.appliedDate || "Scheduled",
      time: "Pending",
      score: c.score,
    }));
  const interviews = [...baseInterviews, ...dynamicInterviews];
  const visible = interviews.filter((item) => tab === "all" || item.status === tab);
  return (
    <div className="org-page">
      <PageHeading title="Interview sessions & intelligence hub" description="Monitor AI candidate interviews, review evaluation evidence, and calibrate your interview process." action={<><Link className="org-btn org-btn-secondary" to="/org/interviews/calibration"><SlidersHorizontal /> Process calibration</Link><Link className="org-btn org-btn-primary" to="/org/interviews/start"><Plus /> Start interview</Link></>} />
      <div className="org-tabs">{["all", "upcoming", "in_progress", "completed"].map((item) => <button type="button" key={item} onClick={() => setTab(item)} className={`org-tab${tab === item ? " active" : ""}`}>{item.replace("_", " ")}</button>)}</div>
      <div className="org-list">
        {visible.map((interview) => {
          const candidate = orgStore.getCandidates().find((item) => item.id === interview.candidateId);
          return <article className="org-card org-entity-card row" key={interview.id}>
            <div className="org-entity-main"><div className="org-entity-title-row"><span className="org-int-icon"><Video /></span><h2 className="org-entity-title">{interview.candidateName}</h2><span className={statusClass(interview.status)}>{interview.status.replace("_", " ")}</span></div><p className="org-entity-meta">{interview.jobTitle} · {interview.date} · {interview.time}</p></div>
            <div className="org-entity-actions">
              {interview.score && <span className="org-chip org-chip-primary">Score {interview.score}</span>}
              <Link className="org-btn org-btn-secondary" to={`/org/interviews/${interview.id}?candidate=${candidate?.id || ""}`}>View intelligence <ArrowRight /></Link>
              {interview.status !== "completed" ? (
                <button
                  className="org-btn org-btn-primary"
                  type="button"
                  onClick={() => onStartInterview(interview.candidateId)}
                >
                  Start / resume
                </button>
              ) : (
                <button
                  className="org-btn org-btn-secondary org-btn-xs"
                  type="button"
                  onClick={() => onStartInterview(interview.candidateId)}
                  title="Re-run or conduct another live session"
                >
                  Re-interview
                </button>
              )}
            </div>
          </article>;
        })}
      </div>
    </div>
  );
}

function StartInterview({ company, onStarted }: { company: string; onStarted: (id: string) => void }) {
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const [candidateId, setCandidateId] = useState(() => {
    const requested = params.get("candidateId");
    return orgStore.getCandidates().some((candidate) => candidate.id === requested)
      ? requested || ""
      : orgStore.getCandidates()[0]?.id || "";
  });
  const [interviewType, setInterviewType] = useState<"behavioral" | "technical" | "mixed" | "system-design">("mixed");
  const [difficulty, setDifficulty] = useState<"beginner" | "intermediate" | "advanced">("intermediate");
  const [questionCount, setQuestionCount] = useState(8);
  const [jobId, setJobId] = useState(() => {
    const requested = params.get("jobId");
    return orgStore.getJobById(requested || "")?.id || orgStore.getJobs()[0]?.id || "";
  });
  const [message, setMessage] = useState("");
  const start = (event: React.FormEvent) => {
    event.preventDefault();
    const candidate = orgStore.getCandidates().find((item) => item.id === candidateId);
    const job = orgStore.getJobById(jobId);
    if (!candidate || !job) {
      setMessage("Select a candidate and a job before starting.");
      return;
    }
    const cvText = candidate.cvSummary?.trim() || `Candidate Profile for ${candidate.name}, applying for ${candidate.jobTitle || job.title}.`;
    const jobDesc = job.description?.trim() || `${job.title} role description and evaluation rubric.`;
    const sessionId = `org-session-${candidate.id}-${Date.now()}`;
    try {
      sessionStorage.setItem("commio.org.live-session", JSON.stringify({
        sessionId,
        company,
        organization: true,
        candidate: {
          id: candidate.id,
          name: candidate.name,
          cv_text: cvText,
        },
        job: {
          id: job.id,
          title: job.title,
          description: jobDesc,
          evaluationCriteria: job.evaluationCriteria,
        },
        config: {
          interviewType,
          questionCount,
          difficulty,
        },
      }));
    } catch {
      setMessage("Interview setup could not be saved in this browser session. Check browser storage settings and try again.");
      return;
    }
    orgStore.startInterview(candidate.id);
    orgStore.updateCandidateStage(candidate.id, "interview_scheduled");
    onStarted(sessionId);
  };
  return (
    <div className="org-page">
      <Link className="org-back" to="/org/interviews"><ArrowLeft /> Back to interviews</Link>
      <PageHeading title="Start organization interview" description="Select a candidate and role to open the interview workspace." />
      <form className="org-card org-form-section" onSubmit={start}>
        <h2 className="org-form-section-title"><Video /> Interview setup</h2>
        <div className="org-form-grid cols-2">
          <Field label="Candidate"><select className="org-select" value={candidateId} onChange={(event) => setCandidateId(event.target.value)}>{orgStore.getCandidates().map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.name} · {candidate.jobTitle}</option>)}</select></Field>
          <Field label="Job"><select className="org-select" value={jobId} onChange={(event) => setJobId(event.target.value)}>{orgStore.getJobs().map((job) => <option key={job.id} value={job.id}>{job.title}</option>)}</select></Field>
          <Field label="Interview type"><select className="org-select" value={interviewType} onChange={(event) => setInterviewType(event.target.value as typeof interviewType)}><option value="mixed">Mixed</option><option value="behavioral">Behavioral</option><option value="technical">Technical</option><option value="system-design">System design</option></select></Field>
          <Field label="Difficulty"><select className="org-select" value={difficulty} onChange={(event) => setDifficulty(event.target.value as typeof difficulty)}><option value="beginner">Beginner</option><option value="intermediate">Intermediate</option><option value="advanced">Advanced</option></select></Field>
          <Field label="Question count"><select className="org-select" value={questionCount} onChange={(event) => setQuestionCount(Number(event.target.value))}>{[5, 8, 10, 12].map((count) => <option key={count} value={count}>{count} questions</option>)}</select></Field>
        </div>
        {message && <p className="org-form-error" role="alert">{message}</p>}
        <div className="org-modal-actions"><button className="org-btn org-btn-primary" type="submit"><Video /> Open interview workspace</button></div>
        <p className="org-form-section-desc">The live room will use this candidate's CV context, job description, and the configured live interview providers.</p>
      </form>
    </div>
  );
}

function CandidateReport({
  candidateId,
  title = "Candidate evaluation report",
  onStartInterview,
}: {
  candidateId: string;
  title?: string;
  onStartInterview?: (id: string) => void;
}) {
  const report = generateCandidateReport(candidateId);
  const evidence = generateXRayEvidence(candidateId);
  return (
    <div className="org-page">
      <Link className="org-back" to="/org/candidates"><ArrowLeft /> Back to candidates</Link>
      <PageHeading
        title={title}
        description={`${report.candidateName} · ${report.jobTitle} · ${report.recommendation}`}
        action={
          <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
            {onStartInterview && (
              <button
                type="button"
                className="org-btn org-btn-primary"
                onClick={() => onStartInterview(candidateId)}
              >
                <Video size={16} /> Start / resume interview
              </button>
            )}
            <span className="org-score-badge">{report.overallScore}<small>/100</small></span>
          </div>
        }
      />
      <div className="org-metrics cols-4">
        <Metric label="CV match" value={report.cvMatchScore} detail="score" icon={<FileText />} tone="teal" />
        <Metric label="Technical depth" value={report.technicalDepthScore} detail="score" icon={<Sparkles />} tone="blue" />
        <Metric label="Problem solving" value={report.problemSolvingScore} detail="score" icon={<Activity />} tone="purple" />
        <Metric label="Evidence coverage" value={report.cvEvidenceCoverage} detail="coverage" icon={<CheckCircle2 />} tone="emerald" />
      </div>
      <section className="org-card org-card-pad">
        <h2 className="org-panel-title">Executive summary</h2><p className="org-detail-copy">{report.summary}</p>
        <div className="org-detail-grid">
          <div><h3 className="org-panel-title">Strengths</h3><ul className="org-requirements">{report.strengths.map((item) => <li key={item}><CheckCircle2 />{item}</li>)}</ul></div>
          <div><h3 className="org-panel-title">Development areas</h3><ul className="org-requirements">{report.improvements.map((item) => <li key={item}><CircleHelp />{item}</li>)}</ul></div>
        </div>
      </section>
      <section className="org-card org-table-wrap"><div className="org-card-head"><h2 className="org-panel-title">Evidence X-Ray</h2></div><table className="org-table"><thead><tr><th>Requirement</th><th>Category</th><th>Status</th><th>Confidence</th><th>Evidence</th></tr></thead><tbody>{evidence.map((item) => <tr key={item.id}><td className="cell-name">{item.requirementName}</td><td>{item.category}</td><td><span className={`org-status-pill ${item.status.toLowerCase()}`}>{item.status}</span></td><td>{item.confidenceScore}%</td><td>{item.citationText || item.evidenceSource}</td></tr>)}</tbody></table></section>
      <section className="org-card org-table-wrap"><div className="org-card-head"><h2 className="org-panel-title">Evaluation rubric</h2></div><table className="org-table"><thead><tr><th>Criterion</th><th>Weight</th><th>Score</th><th>Comments</th></tr></thead><tbody>{report.rubricScores.map((item) => <tr key={item.criterionName}><td className="cell-name">{item.criterionName}</td><td>{item.weight}%</td><td>{item.score}/100</td><td>{item.comments}</td></tr>)}</tbody></table></section>
      <section className="org-card org-card-pad"><h2 className="org-panel-title">Interview transcript</h2><div className="org-transcript">{report.transcript.map((item, index) => <div className="org-transcript-item" key={`${item.timestamp}-${index}`}><strong>{item.timestamp} · {item.speaker}</strong><p>{item.text}</p></div>)}</div></section>
    </div>
  );
}

function CalibrationPage() {
  const calibration = generateInterviewCalibrationData();
  return <div className="org-page"><Link className="org-back" to="/org/interviews"><ArrowLeft /> Back to interviews</Link><PageHeading title="Interview process calibration" description="Check whether interview questions and evaluation rubrics measure the skills your teams intend to assess." /><div className="org-metrics"><Metric label="Intent measurement alignment" value={calibration.intentMeasurementAlignment} detail="high precision" icon={<CheckCircle2 />} tone="teal" /><Metric label="Process accuracy" value={calibration.overallProcessAccuracyScore} detail="/ 100" icon={<BarChart3 />} tone="blue" /><article className="org-card org-metric"><div className="org-metric-label">Rubric signal-to-noise ratio</div><strong className="org-metric-value">{calibration.rubricSignalToNoiseRatio}</strong></article></div><div className="org-card org-table-wrap"><table className="org-table"><thead><tr><th>Question prompt</th><th>Competency</th><th>Discrimination index</th><th>Status</th></tr></thead><tbody>{calibration.questionEfficacy.map((item) => <tr key={item.questionText}><td>{item.questionText}</td><td>{item.measuredCompetency}</td><td>{item.discriminationIndex}</td><td><span className={statusClass(item.status === "Needs Recalibration" ? "draft" : "active")}>{item.status}</span></td></tr>)}</tbody></table></div></div>;
}

function AnalyticsFunnel({ candidates }: { candidates: ReturnType<typeof orgStore.getCandidates> }) {
  const stages: HiringStage[] = ["applied", "in_review", "interview_scheduled", "interview_completed", "shortlisted", "hired"];
  const max = Math.max(candidates.length, 1);
  return <section className="org-card org-card-pad"><h2 className="org-panel-title">Hiring pipeline funnel</h2><div className="org-funnel">{stages.map((stage) => { const count = candidates.filter((candidate) => candidate.stage === stage).length; return <div className="org-funnel-row" key={stage}><div><strong>{stageLabels[stage]}</strong><span>{count} candidates</span></div><div className="org-funnel-track"><span style={{ width: `${Math.max(count / max * 100, count ? 8 : 0)}%` }} /></div></div>; })}</div></section>;
}

function ReportsPage() {
  const candidates = orgStore.getCandidates();
  const jobs = orgStore.getJobs();
  const applications = orgStore.getApplications();
  const scored = applications.filter((item) => item.cvFilterResult);
  const averageScore = scored.length ? Math.round(scored.reduce((sum, item) => sum + (item.cvFilterResult?.compatibilityScore ?? 0), 0) / scored.length) : 0;
  return <div className="org-page"><PageHeading title="Hiring intelligence & analytics" description="Pipeline analytics, conversion throughput, and individual candidate evaluation reports." action={<button className="org-btn org-btn-secondary" type="button" onClick={() => window.print()}><BarChart3 /> Print report</button>} /><div className="org-metrics cols-4"><Metric label="Active jobs" value={jobs.filter((job) => job.status === "active").length} detail="currently open" icon={<Briefcase />} tone="teal" /><Metric label="Candidates" value={candidates.length} detail="in directory" icon={<Users />} tone="blue" /><Metric label="Applications" value={applications.length} detail="received" icon={<FileText />} tone="purple" /><Metric label="Average CV score" value={averageScore} detail="/ 100" icon={<Sparkles />} tone="emerald" /></div><AnalyticsFunnel candidates={candidates} /><section><div className="org-section-head"><h2>Candidate AI reports</h2></div><CandidateTable candidates={candidates} onChange={() => undefined} /></section></div>;
}

function SettingsPage() {
  const [tab, setTab] = useState<"members" | "roles" | "evaluation">("members");
  const [notice, setNotice] = useState("");
  const members = [
    { name: "Reem Elshamly", email: "reem@acme.com", role: "Owner & Admin", status: "Active" },
    { name: "Khaled Hassan", email: "khaled@acme.com", role: "Recruiter", status: "Active" },
    { name: "Noura Mahmoud", email: "noura@acme.com", role: "Hiring Manager", status: "Invited" },
  ];
  return <div className="org-page"><PageHeading title="Organization settings" description="Manage organization members, roles, permissions, and evaluation defaults." action={<button className="org-btn org-btn-primary" type="button" onClick={() => setNotice("Team invitations can be sent after organization email delivery is configured.")}><Plus /> Invite team member</button>} />{notice && <div className="org-alert" role="status">{notice}<button type="button" onClick={() => setNotice("")} aria-label="Dismiss">×</button></div>}<nav className="org-tabs">{(["members", "roles", "evaluation"] as const).map((item) => <button className={`org-tab${tab === item ? " active" : ""}`} type="button" key={item} onClick={() => setTab(item)}>{item === "members" ? "Members" : item === "roles" ? "Roles & permissions" : "Evaluation settings"}</button>)}</nav>{tab === "members" ? <div className="org-card org-table-wrap"><table className="org-table"><thead><tr><th>Member</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead><tbody>{members.map((member) => <tr key={member.email}><td><span className="cell-name">{member.name}</span><span className="cell-sub">{member.email}</span></td><td>{member.role}</td><td><span className={statusClass(member.status === "Active" ? "active" : "draft")}>{member.status}</span></td><td><button className="org-btn org-btn-secondary org-btn-xs" type="button" onClick={() => setNotice(`Member role settings for ${member.name} are ready to configure.`)}>Edit role</button></td></tr>)}</tbody></table></div> : tab === "roles" ? <section className="org-card org-card-pad"><h2 className="org-panel-title">Role permissions</h2><p className="org-detail-copy">Use clear access levels for recruiters, hiring managers, and interviewers. Member permissions can be assigned when inviting or editing a team member.</p><div className="org-detail-stat"><span>Recruiter</span><strong>Manage jobs, candidates, and interviews</strong></div><div className="org-detail-stat"><span>Hiring manager</span><strong>Review candidates and submit hiring decisions</strong></div><div className="org-detail-stat"><span>Interviewer</span><strong>Conduct assigned interviews and view reports</strong></div></section> : <section className="org-card org-card-pad"><h2 className="org-panel-title">Global evaluation defaults</h2><p className="org-detail-copy">Default AI scoring weights for new job rubrics. Job-specific criteria can be edited on each job.</p><div className="org-detail-stat"><span>Role expertise</span><strong>40%</strong></div><div className="org-detail-stat"><span>Problem solving</span><strong>30%</strong></div><div className="org-detail-stat"><span>Communication</span><strong>30%</strong></div></section>}</div>;
}

export const PublicJobApplication: React.FC = () => {
  const { jobId = "" } = useParams();
  const navigate = useNavigate();
  const job = orgStore.getJobById(jobId);
  const applicationForm = orgStore.getApplicationForm(jobId);
  const fields = applicationForm?.fields.length ? applicationForm.fields : defaultFormFields;
  const [responses, setResponses] = useState<Record<string, string>>({});
  const [cvText, setCvText] = useState("");
  const [cvFileName, setCvFileName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (!job || !applicationForm?.isPublished) {
    return (
      <main className="org-public-shell">
        <section className="org-card org-public-card">
          <Link className="org-brand" to="/" aria-label="Commio home"><img src="/logo.png" alt="Commio" /></Link>
          <h1>Applications are unavailable</h1>
          <p>This job is not currently accepting applications.</p>
          <Link className="org-btn org-btn-primary" to="/">Return to Commio</Link>
        </section>
      </main>
    );
  }

  const setResponse = (id: string, value: string) => {
    setResponses((current) => ({ ...current, [id]: value }));
  };
  const handleFile = async (file: File | undefined, id: string) => {
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      setError("Choose a file smaller than 10 MB.");
      return;
    }
    setCvFileName(file.name);
    setResponse(id, file.name);
    setError("");
    if (file.type === "text/plain" || file.name.toLowerCase().endsWith(".txt")) {
      try {
        setCvText((await file.text()).slice(0, 12000));
      } catch {
        setError("The selected CV text file could not be read.");
      }
    }
  };
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!applicationForm.isPublished) {
      setError("This application form is no longer accepting responses.");
      return;
    }
    const name = responses.name?.trim();
    const email = responses.email?.trim();
    if (!name || !email) {
      setError("Enter your name and email address to apply.");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      orgStore.submitApplication({
        jobId: job.id,
        jobTitle: job.title,
        candidateName: name,
        candidateEmail: email,
        candidatePhone: responses.phone,
        cvText: cvText.trim(),
        cvFileName: cvFileName || responses.cv || undefined,
        formResponses: responses,
      });
      navigate(`/join/${job.id}/thank-you`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Your application could not be submitted.");
      setSubmitting(false);
    }
  };

  return (
    <main className="org-public-shell">
      <header className="org-public-header"><Link className="org-brand" to="/" aria-label="Commio home"><img src="/logo.png" alt="Commio" /></Link><span>AI-powered hiring platform</span></header>
      <section className="org-public-content">
        <div className="org-public-intro">
          <span className="org-chip org-chip-primary"><Briefcase /> {job.department}</span>
          <h1>{applicationForm.title}</h1>
          <p>{applicationForm.description}</p>
          <div className="org-public-job">{job.title} <span>·</span> {job.location}</div>
        </div>
        <form className="org-card org-public-form" onSubmit={submit}>
          {fields.map((field) => (
            <div className="org-field" key={field.id}>
              <label htmlFor={`application-${field.id}`}>{field.label}{field.required && <span className="org-required">*</span>}</label>
              {field.type === "textarea" ? (
                <textarea id={`application-${field.id}`} className="org-textarea" required={field.required} placeholder={field.placeholder} value={responses[field.id] || ""} onChange={(event) => setResponse(field.id, event.target.value)} />
              ) : field.type === "file" ? (
                <div className="org-public-file">
                  <input id={`application-${field.id}`} type="file" accept=".pdf,.doc,.docx,.txt" aria-label={field.label} required={field.required && !cvText.trim()} onChange={(event) => void handleFile(event.target.files?.[0], field.id)} />
                  <span>{cvFileName || field.placeholder || "Upload your CV"}</span>
                  <small>PDF, DOCX, or TXT · up to 10 MB. Paste CV text below if the document is not plain text.</small>
                  <textarea className="org-textarea" aria-label="CV or resume text" rows={5} placeholder="Paste your CV / resume text here for AI compatibility review…" value={cvText} onChange={(event) => setCvText(event.target.value)} required={field.required && !cvFileName} />
                </div>
              ) : (
                <input id={`application-${field.id}`} className="org-input" type={field.type === "phone" ? "tel" : field.type} required={field.required} placeholder={field.placeholder} value={responses[field.id] || ""} onChange={(event) => setResponse(field.id, event.target.value)} />
              )}
            </div>
          ))}
          {error && <p className="org-form-error" role="alert">{error}</p>}
          <button className="org-btn org-btn-primary org-public-submit" type="submit" disabled={submitting}>{submitting ? "Submitting…" : "Submit application"}</button>
          <p className="org-public-note">Your CV will be evaluated for compatibility with this role before advancing to the interview phase.</p>
        </form>
      </section>
    </main>
  );
};

export const ApplicationThankYouPage: React.FC = () => {
  const { jobId = "" } = useParams();
  const job = orgStore.getJobById(jobId);
  return (
    <main className="org-public-shell">
      <header className="org-public-header"><Link className="org-brand" to="/" aria-label="Commio home"><img src="/logo.png" alt="Commio" /></Link></header>
      <section className="org-card org-public-card org-thank-you">
        <CheckCircle2 aria-hidden="true" />
        <h1>Application submitted</h1>
        <p>Thank you for applying{job ? ` to the ${job.title} position` : ""}. Your application is in the hiring pipeline.</p>
        {job && <div className="org-public-job">{job.title} <span>·</span> {job.department}</div>}
        <Link className="org-btn org-btn-secondary" to={`/join/${jobId}`}>Submit another application</Link>
      </section>
    </main>
  );
};
