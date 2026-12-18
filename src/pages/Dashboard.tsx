import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowUp,
  Plus,
  Presentation,
  Users,
  Mic,
  Video,
  Smile,
  MessageSquare,
  Layers,
  ArrowRight,
  X,
  Check,
  CheckCircle2,
  AlertCircle,
  CheckCircle,
  Sparkles,
  Target,
  MessageCircle,
} from "lucide-react";
import { Sidebar } from "../components/Sidebar";
import { BackgroundWaves } from "../components/BackgroundWaves";
import { dashboardService } from "../services/dashboardService";
import type { DashboardData } from "../types/dashboard";

export const Dashboard: React.FC = () => {
  const navigate = useNavigate();
  const [data, setData] = useState<DashboardData | null>(null);
  const [activeModal, setActiveModal] = useState<"focus" | "strengths" | "improve" | null>(null);
  const [selectedPills, setSelectedPills] = useState<string[]>(["Speaking pace", "Filler words"]);
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  const [userName, setUserName] = useState("Reem");

  useEffect(() => {
    try {
      const savedProfile = JSON.parse(sessionStorage.getItem("commioProfile") || "{}");
      if (typeof savedProfile.fullName === "string" && savedProfile.fullName.trim()) {
        const first = savedProfile.fullName.trim().split(" ")[0];
        setUserName(first);
      }
    } catch {
      // keep default
    }

    dashboardService.getDashboardData().then((res) => {
      setData(res);
      if (res.selectedFocusAreas) {
        setSelectedPills(res.selectedFocusAreas);
      }
    });
  }, []);

  // Background wave scroll sync
  useEffect(() => {
    const handleScroll = () => {
      const scrollWave = document.querySelector(".background-waves") as HTMLElement;
      if (!scrollWave) return;
      const scrollY = window.scrollY || window.pageYOffset;
      const offset = Math.min(Math.max(-scrollY * 0.18, -80), 28);
      const bob = Math.sin(scrollY * 0.011) * 16;
      scrollWave.style.setProperty("--wave-shift", `${offset + bob}px`);
    };

    window.addEventListener("scroll", handleScroll, { passive: true });
    return () => window.removeEventListener("scroll", handleScroll);
  }, []);

  // ESC to close modal
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setActiveModal(null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const showToast = (msg: string) => {
    setToastMessage(msg);
    setTimeout(() => {
      setToastMessage(null);
    }, 3000);
  };

  const handleTogglePill = (area: string) => {
    if (selectedPills.includes(area)) {
      setSelectedPills(selectedPills.filter((p) => p !== area));
    } else {
      if (selectedPills.length >= 4) {
        showToast("You can select up to 4 focus areas.");
        return;
      }
      setSelectedPills([...selectedPills, area]);
    }
  };

  const handleApplyFocus = async () => {
    await dashboardService.updateFocusAreas(selectedPills);
    setActiveModal(null);
    showToast("Your focus areas have been saved.");
  };

  const getFocusSummary = () => {
    if (selectedPills.length === 0) return "No focus areas selected";
    if (selectedPills.length <= 2) return selectedPills.join(", ");
    return `${selectedPills.slice(0, 2).join(", ")} +${selectedPills.length - 2} more`;
  };

  const getCategoryIcon = (iconName: string) => {
    switch (iconName) {
      case "mic":
        return <Mic size={18} />;
      case "video":
        return <Video size={18} />;
      case "smile":
        return <Smile size={18} />;
      case "message-square":
        return <MessageSquare size={18} />;
      case "layers":
        return <Layers size={18} />;
      default:
        return <Layers size={18} />;
    }
  };

  const availableAreas = data?.availableFocusAreas || [
    "Speaking pace",
    "Filler words",
    "Vocal variation",
    "Eye contact",
    "Hand gestures",
    "Posture",
    "Facial expressions",
    "Confidence",
    "Content organization",
  ];

  const overallScore = data?.score ?? 78;

  const categories = data?.categories || [
    {
      id: "voice",
      title: "Voice & Delivery",
      description: "Tone, pitch, variation and pace.",
      icon: "mic",
      path: "/voice-analysis",
      score: 84,
    },
    {
      id: "body-language",
      title: "Body Language",
      description: "Posture, gestures and eye contact.",
      icon: "video",
      path: "/body-language-analysis",
      score: 78,
    },
    {
      id: "face",
      title: "Facial Expressions",
      description: "Expression, engagement and emphasis.",
      icon: "smile",
      path: "/face-analysis",
      score: 80,
    },
    {
      id: "speech",
      title: "Speech",
      description: "Fluency, pronunciation and filler words.",
      icon: "message-square",
      path: "/speech-analysis",
      score: 64,
    },
    {
      id: "content",
      title: "Content",
      description: "Topics, key points and relevance.",
      icon: "layers",
      path: "/content-analysis",
      score: 86,
    },
  ];

  return (
    <div className="app">
      <BackgroundWaves />
      <Sidebar />

      <main className="main">
        <div className="content">
          {/* UNIFIED HERO OVERVIEW */}
          <section className="dashboard-hero">
            <div className="hero-welcome">
              <div className="hero-pill-tag">
                <Sparkles size={13} />
                <span>Personal Performance</span>
              </div>
              <h1>Welcome back, {userName || "Reem"}</h1>
              <p>Here is your current communication standing. Practice sessions to improve your score.</p>

              <div className="hero-pills-row">
                <button
                  type="button"
                  className="hero-badge strength-badge"
                  onClick={() => setActiveModal("strengths")}
                >
                  <ArrowUp size={14} />
                  <span>Strengths</span>
                  <span className="hero-badge-count">{data?.strengths?.length || 2}</span>
                </button>

                <button
                  type="button"
                  className="hero-badge improve-badge"
                  onClick={() => setActiveModal("improve")}
                >
                  <Plus size={14} />
                  <span>Areas to Improve</span>
                  <span className="hero-badge-count">{data?.improvements?.length || 2}</span>
                </button>
              </div>
            </div>

            <div className="hero-score-box">
              <div className="score">
                <svg viewBox="0 0 36 36">
                  <defs>
                    <linearGradient id="scoreGradient" x1="0%" y1="0%" x2="100%" y2="100%">
                      <stop offset="0%" stopColor="#10c796" />
                      <stop offset="100%" stopColor="#10b8e4" />
                    </linearGradient>
                  </defs>

                  <path
                    className="score-bg"
                    d="M18 2.0845 a15.9155 15.9155 0 0 1 0 31.831 a15.9155 15.9155 0 0 1 0 -31.831"
                  />
                  <path
                    className="score-progress"
                    d="M18 2.0845 a15.9155 15.9155 0 0 1 0 31.831 a15.9155 15.9155 0 0 1 0 -31.831"
                    style={{ strokeDasharray: `${overallScore} 100` }}
                  />
                </svg>

                <div className="score-number">
                  <strong>{overallScore}</strong>
                  <span>/100</span>
                </div>
              </div>
              <span className="hero-score-label">Overall Score</span>
            </div>
          </section>

          {/* PRACTICE MODES */}
          <section className="section">
            <div className="section-heading-clean">
              <h2>Practice Modes</h2>
            </div>

            <div className="practice-cards-grid">
              {/* INTERVIEW (PRIMARY) */}
              <div
                className="practice-card practice-card-active"
                onClick={() => navigate("/personal-interview")}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    navigate("/personal-interview");
                  }
                }}
              >
                <div className="practice-card-header">
                  <div className="practice-icon-wrapper interview-icon">
                    <Users size={22} />
                  </div>
                  <span className="practice-action-pill">
                    Start Session
                    <ArrowRight size={13} />
                  </span>
                </div>
                <div className="practice-card-body">
                  <h3>Mock Interview</h3>
                  <p>Practice simulated interview questions with live audio, posture, and facial feedback.</p>
                </div>
              </div>

              {/* PRESENTATION (ENABLED) */}
              <div
                className="practice-card practice-card-active"
                onClick={() => navigate("/presentation")}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    navigate("/presentation");
                  }
                }}
              >
                <div className="practice-card-header">
                  <div className="practice-icon-wrapper presentation-icon">
                    <Presentation size={22} />
                  </div>
                  <span className="practice-action-pill">
                    Analyze Presentation
                    <ArrowRight size={13} />
                  </span>
                </div>
                <div className="practice-card-body">
                  <h3>Presentation</h3>
                  <p>Upload a presentation video for body language coaching and content structure analysis.</p>
                </div>
              </div>

              <div
                className="practice-card practice-card-active practice-card-role-play"
                onClick={() => navigate("/free-role-play")}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    navigate("/free-role-play");
                  }
                }}
              >
                <div className="practice-card-header">
                  <div className="practice-icon-wrapper interview-icon">
                    <MessageCircle size={22} />
                  </div>
                  <span className="practice-action-pill">
                    Start Practicing
                    <ArrowRight size={13} />
                  </span>
                </div>
                <div className="practice-card-body">
                  <h3>Free Role Play</h3>
                  <p>Practice real conversations with an AI-simulated person, then review a report grounded in your conversation.</p>
                </div>
              </div>
            </div>
          </section>

          {/* SKILLS BREAKDOWN */}
          <section className="section">
            <div className="section-heading-clean">
              <h2>Skill Breakdown</h2>
              <p>Select any skill to view deep dive metrics and session recommendations.</p>
            </div>

            <div className="skills-compact-grid">
              {categories.map((cat) => {
                const catScore = cat.score ?? 78;
                return (
                  <div
                    key={cat.id}
                    className="skill-compact-card"
                    onClick={() => navigate(cat.path)}
                    role="button"
                    tabIndex={0}
                  >
                    <div className="skill-compact-top">
                      <div className="skill-compact-icon">{getCategoryIcon(cat.icon)}</div>
                      <span className="skill-compact-score">{catScore}%</span>
                    </div>

                    <div className="skill-compact-title">{cat.title}</div>

                    <div className="skill-compact-bar">
                      <div
                        className="skill-compact-fill"
                        style={{ width: `${Math.min(100, Math.max(10, catScore))}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            {/* INTEGRATED FOCUS & TRAINING PLAN STRIP */}
            <div className="focus-inline-strip">
              <div className="focus-inline-left">
                <div className="focus-inline-icon">
                  <Target size={18} />
                </div>
                <div className="focus-inline-text">
                  <span className="focus-inline-label">Current Focus:</span>
                  <span className="focus-inline-value">{getFocusSummary()}</span>
                </div>
                <button
                  type="button"
                  className="focus-inline-edit-btn"
                  onClick={() => setActiveModal("focus")}
                >
                  Edit Focus
                </button>
              </div>

              <button
                type="button"
                className="focus-inline-plan-btn"
                onClick={() => navigate("/plan")}
              >
                <span>Training Plan</span>
                <ArrowRight size={15} />
              </button>
            </div>
          </section>
        </div>
      </main>

      {/* FOCUS MODAL */}
      <div
        id="focusModal"
        className={`modal-overlay${activeModal === "focus" ? " open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setActiveModal(null);
        }}
      >
        <div className="modal">
          <div className="modal-header">
            <h2 className="modal-title">Your focus</h2>
            <button
              className="modal-close"
              type="button"
              onClick={() => setActiveModal(null)}
            >
              <X size={18} />
            </button>
          </div>

          <div className="selection-header">
            <span>Select up to 4 areas you want to practice</span>
            <span className="selected-badge" id="selectedCount">
              {selectedPills.length} selected
            </span>
          </div>

          <div className="pill-grid">
            {availableAreas.map((area) => {
              const isSelected = selectedPills.includes(area);
              return (
                <button
                  key={area}
                  className={`focus-pill${isSelected ? " selected" : ""}`}
                  data-selected={String(isSelected)}
                  type="button"
                  onClick={() => handleTogglePill(area)}
                >
                  <span className="pill-check">
                    {isSelected && <Check size={14} />}
                  </span>
                  <span>{area}</span>
                </button>
              );
            })}
          </div>

          <div className="modal-footer">
            <button className="done-btn" type="button" onClick={handleApplyFocus}>
              Done
            </button>
          </div>
        </div>
      </div>

      {/* STRENGTHS MODAL */}
      <div
        id="strengthsModal"
        className={`modal-overlay${activeModal === "strengths" ? " open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setActiveModal(null);
        }}
      >
        <div className="modal">
          <div className="modal-header">
            <h2 className="modal-title">Your strengths</h2>
            <button
              className="modal-close"
              type="button"
              onClick={() => setActiveModal(null)}
            >
              <X size={18} />
            </button>
          </div>

          <div className="detail-list">
            {(data?.strengths || [
              {
                title: "Clear tone",
                description: "Your voice remains articulate and easy to follow.",
              },
              {
                title: "Eye contact",
                description: "You maintain consistent visual engagement.",
              },
            ]).map((item, idx) => (
              <div key={idx} className="detail-item">
                <CheckCircle2 size={20} color="#10c796" />
                <span>
                  <strong>{item.title}:</strong> {item.description}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* IMPROVEMENT MODAL */}
      <div
        id="improveModal"
        className={`modal-overlay${activeModal === "improve" ? " open" : ""}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) setActiveModal(null);
        }}
      >
        <div className="modal">
          <div className="modal-header">
            <h2 className="modal-title">Areas to improve</h2>
            <button
              className="modal-close"
              type="button"
              onClick={() => setActiveModal(null)}
            >
              <X size={18} />
            </button>
          </div>

          <div className="detail-list">
            {(data?.improvements || [
              {
                title: "Pacing",
                description: "Slow down slightly during introductory sections.",
              },
              {
                title: "Filler words",
                description: "Reduce frequent use of \"um\" and \"like\".",
              },
            ]).map((item, idx) => (
              <div key={idx} className="detail-item warning">
                <AlertCircle size={20} color="#e59819" />
                <span>
                  <strong>{item.title}:</strong> {item.description}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* TOAST */}
      <div id="toast" className={`toast${toastMessage ? " show" : ""}`}>
        <CheckCircle size={18} />
        <span id="toastMessage">{toastMessage || "Done"}</span>
      </div>
    </div>
  );
};
