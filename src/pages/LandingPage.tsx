import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import "../styles/style.css";

export const LandingPage: React.FC = () => {
  const heroVisualRef = useRef<HTMLElement | null>(null);
  const birdRef = useRef<HTMLDivElement | null>(null);
  const lidRef = useRef<HTMLDivElement | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [navbarHidden, setNavbarHidden] = useState(false);

  // Navbar scroll direction detection
  useEffect(() => {
    let previousScrollY = window.scrollY;

    const handleScroll = () => {
      const currentScrollY = window.scrollY;
      if (currentScrollY <= 0 || currentScrollY < previousScrollY) {
        setNavbarHidden(false);
      } else if (currentScrollY > previousScrollY) {
        setNavbarHidden(true);
      }
      previousScrollY = currentScrollY;
    };

    window.addEventListener("scroll", handleScroll, { passive: true });
    return () => window.removeEventListener("scroll", handleScroll);
  }, []);

  // Bird physics & blink interaction
  useEffect(() => {
    const heroVisual = heroVisualRef.current;
    const bird = birdRef.current;
    const lid = lidRef.current;
    if (!heroVisual || !bird) return;

    const MAX_ROTATION = 13;
    const MAX_MOVEMENT = 7;
    const HOVER_SCALE = 1.035;
    const SPEED = 6;

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const current = { x: 0, y: 0, rot: 0, scale: 1 };
    const target = { x: 0, y: 0, rot: 0, scale: 1 };

    let running = false;
    let lastTime = 0;
    let blinkTimer: any = null;

    function startLoop() {
      if (running) return;
      running = true;
      lastTime = performance.now();
      requestAnimationFrame(tick);
    }

    function tick(now: number) {
      const dt = Math.min((now - lastTime) / 1000, 0.05);
      lastTime = now;
      const k = 1 - Math.exp(-SPEED * dt);

      current.x += (target.x - current.x) * k;
      current.y += (target.y - current.y) * k;
      current.rot += (target.rot - current.rot) * k;
      current.scale += (target.scale - current.scale) * k;

      if (bird) {
        bird.style.transform =
          `translate(-50%, -50%) ` +
          `translate3d(${current.x.toFixed(2)}px, ${current.y.toFixed(2)}px, 0) ` +
          `rotate(${current.rot.toFixed(2)}deg) ` +
          `scale(${current.scale.toFixed(4)})`;
      }

      const settled =
        Math.abs(target.x - current.x) < 0.01 &&
        Math.abs(target.y - current.y) < 0.01 &&
        Math.abs(target.rot - current.rot) < 0.01 &&
        Math.abs(target.scale - current.scale) < 0.0005;

      if (settled) {
        running = false;
      } else {
        requestAnimationFrame(tick);
      }
    }

    function onPointerMove(event: PointerEvent) {
      if (reduceMotion || window.innerWidth <= 950 || !heroVisual) return;
      const rect = heroVisual.getBoundingClientRect();
      const dx = event.clientX - (rect.left + rect.width / 2);
      const dy = event.clientY - (rect.top + rect.height / 2);

      const nx = Math.max(-1, Math.min(1, dx / 450));
      const ny = Math.max(-1, Math.min(1, dy / 450));

      target.rot = nx * MAX_ROTATION;
      target.x = nx * MAX_MOVEMENT;
      target.y = ny * MAX_MOVEMENT;
      startLoop();
    }

    function resetTarget() {
      target.x = target.y = target.rot = 0;
      startLoop();
    }

    // Bird blink animation
    function triggerBlink(double = false) {
      if (!lid) return;
      lid.classList.remove("blink");
      void lid.offsetWidth; // forces reflow to restart animation
      lid.classList.add("blink");
      if (double) setTimeout(() => triggerBlink(false), 650);
    }

    function scheduleBlink() {
      clearTimeout(blinkTimer);
      blinkTimer = setTimeout(() => {
        triggerBlink(Math.random() < 0.2);
        scheduleBlink();
      }, 2500 + Math.random() * 3500);
    }

    if (lid && !reduceMotion) {
      scheduleBlink();
    }

    const onEnter = () => {
      target.scale = HOVER_SCALE;
      triggerBlink(false);
      startLoop();
    };

    const onLeave = () => {
      target.scale = 1;
      startLoop();
    };

    const onClick = () => {
      triggerBlink(true);
    };

    document.addEventListener("pointermove", onPointerMove);
    document.documentElement.addEventListener("pointerleave", resetTarget);
    window.addEventListener("blur", resetTarget);
    bird.addEventListener("pointerenter", onEnter);
    bird.addEventListener("pointerleave", onLeave);
    bird.addEventListener("click", onClick);

    return () => {
      clearTimeout(blinkTimer);
      document.removeEventListener("pointermove", onPointerMove);
      document.documentElement.removeEventListener("pointerleave", resetTarget);
      window.removeEventListener("blur", resetTarget);
      bird.removeEventListener("pointerenter", onEnter);
      bird.removeEventListener("pointerleave", onLeave);
      bird.removeEventListener("click", onClick);
    };
  }, []);

  return (
    <div className="page">
      {/* ===================== NAVIGATION ===================== */}
      <header className={`navbar${navbarHidden ? " navbar-hidden" : ""}`}>
        <Link to="/" className="logo">
          <img src="/logo.png" alt="Commio" className="site-logo" />
        </Link>

        <nav
          id="landing-navigation"
          className={`nav-center${mobileMenuOpen ? " mobile-open" : ""}`}
        >
          <a href="#how-it-works" onClick={() => setMobileMenuOpen(false)}>
            How it works
          </a>
          <a href="#signals" onClick={() => setMobileMenuOpen(false)}>
            Signals
          </a>
          <a href="#privacy" onClick={() => setMobileMenuOpen(false)}>
            Privacy
          </a>
          <Link to="/pricing" onClick={() => setMobileMenuOpen(false)}>
            Pricing
          </Link>
        </nav>

        <div className="nav-right">
          <Link to="/signin" className="signin">
            Sign in
          </Link>
          <Link to="/signin" className="btn nav-cta">
            <span>Try Commio →</span>
          </Link>

          <button
            className={`mobile-menu${mobileMenuOpen ? " is-active" : ""}`}
            id="mobileMenu"
            type="button"
            aria-label={mobileMenuOpen ? "Close menu" : "Open menu"}
            aria-controls="landing-navigation"
            aria-expanded={mobileMenuOpen}
            onClick={() => setMobileMenuOpen((prev) => !prev)}
          >
            <span></span>
          </button>
        </div>
      </header>

      {/* ========================= MAIN ========================= */}
      <main>
        {/* ========================= HERO ========================= */}
        <section className="hero">
          {/* LEFT SIDE */}
          <section className="hero-content">
            <div className="eyebrow">COMMUNICATION INTELLIGENCE, MADE HUMAN</div>

            <h1 className="hero-title">
              Understand how
              <br />
              you <span className="highlight">communicate.</span>
            </h1>

            <p className="hero-description">
              Commio observes the signals in your speech, voice, visual presence, and content — then
              turns real evidence into a calmer next attempt.
            </p>

            <div className="hero-actions">
              {/* Live waveform button */}
              <Link to="/signin" className="btn btn-primary start-btn wave-btn">
                <span className="wave" aria-hidden="true">
                  <span></span>
                  <span></span>
                  <span></span>
                  <span></span>
                  <span></span>
                </span>
                <span className="wave-label">Start a practice</span>
              </Link>

              {/* Watch button with progress ring */}
              <button
                className="btn watch-btn"
                id="watchButton"
                type="button"
                onClick={() => {
                  const el = document.getElementById("how-it-works");
                  if (el) el.scrollIntoView({ behavior: "smooth" });
                }}
              >
                <span className="play-ring" aria-hidden="true">
                  <svg viewBox="0 0 44 44">
                    <circle className="ring-track" cx="22" cy="22" r="19"></circle>
                    <circle className="ring-progress" cx="22" cy="22" r="19"></circle>
                  </svg>
                  <svg className="play-triangle" viewBox="0 0 24 24" fill="currentColor">
                    <path d="M9 6.5v11a1 1 0 001.5.86l8.5-5.5a1 1 0 000-1.72l-8.5-5.5A1 1 0 009 6.5z"></path>
                  </svg>
                </span>
                Watch how it works
              </button>
            </div>

            <div className="privacy-note">
              <span className="lock-icon"></span>
              <span>Your recordings stay yours. You choose what to revisit.</span>
            </div>
          </section>

          {/* RIGHT SIDE: INTERACTIVE BIRD */}
          <section className="hero-visual" ref={heroVisualRef}>
            <div className="orbit-system">
              {/* Orbit lines */}
              <div className="orbit orbit-1"></div>
              <div className="orbit orbit-2"></div>
              <div className="orbit orbit-3"></div>
              <div className="orbit orbit-4"></div>
              <div className="orbit orbit-5"></div>

              {/* Orbit dots */}
              <div className="dot dot-green"></div>
              <div className="dot dot-blue"></div>
              <div className="dot dot-small"></div>
              <div className="dot dot-gray"></div>

              {/* Bird Character */}
              <div className="bird-character" id="birdCharacter" ref={birdRef}>
                <div className="bird-glow"></div>

                {/* Main bird */}
                <img src="/commio-bird.png" className="bird-base" alt="Commio bird" />

                {/* Extra copies used for the wing animation */}
                <img
                  src="/commio-bird.png"
                  className="bird-wing bird-wing-back"
                  alt=""
                  aria-hidden="true"
                />
                <img
                  src="/commio-bird.png"
                  className="bird-wing bird-wing-front"
                  alt=""
                  aria-hidden="true"
                />

                {/* Blink overlay */}
                <div className="bird-blink-layer" aria-hidden="true">
                  <div className="bird-lid" ref={lidRef}></div>
                </div>
              </div>

              {/* Floating labels */}
              <div className="floating-label label-signal">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M11 5L6 9H3v6h3l5 4V5z"></path>
                  <path d="M15.5 8.5a5 5 0 010 7"></path>
                  <path d="M18.5 5.5a9 9 0 010 13"></path>
                </svg>
                <span>observed signal</span>
              </div>

              <div className="floating-label label-context">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M21 11.5a8.38 8.38 0 01-9 8.5 9.9 9.9 0 01-4-.8L3 21l1.8-4.2A8.5 8.5 0 1112 20"></path>
                  <path d="M8 11h.01"></path>
                  <path d="M12 11h.01"></path>
                  <path d="M16 11h.01"></path>
                </svg>
                <span>useful context</span>
              </div>

              <div className="floating-label label-again">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M12 3v4"></path>
                  <path d="M12 17v4"></path>
                  <path d="M3 12h4"></path>
                  <path d="M17 12h4"></path>
                  <path d="M5.6 5.6l2.8 2.8"></path>
                  <path d="M15.6 15.6l2.8 2.8"></path>
                  <path d="M18.4 5.6l-2.8 2.8"></path>
                  <path d="M8.4 15.6l-2.8 2.8"></path>
                </svg>
                <span>try again</span>
              </div>

              <div className="floating-label label-insight">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="12" cy="12" r="9"></circle>
                  <path d="M3 12h18"></path>
                  <path d="M12 3a14 14 0 010 18"></path>
                </svg>
                <span>human insight</span>
              </div>
            </div>
          </section>
        </section>

        {/* ===================== SIGNALS LAYER ===================== */}
        <section className="signal-section" id="signals" aria-labelledby="signal-title">
          <div className="signal-shell">
            <header className="signal-heading">
              <div>
                <p className="signal-eyebrow">The signal layer</p>
                <h2 id="signal-title">
                  Communication leaves <span>signals.</span>
                </h2>
              </div>
              <div className="signal-intro">
                <p>
                  Commio looks beyond the transcript. It combines speech, voice, visual presence
                  and content to understand what happened during a conversation.
                </p>
                <div className="signal-rule" aria-hidden="true">
                  <span></span>
                  <span></span>
                  <span></span>
                </div>
              </div>
            </header>

            <div className="signal-layout">
              <div className="signal-metrics" aria-label="Communication signal scores">
                <article className="metric-card metric-speech">
                  <div className="metric-kicker">
                    <span>01</span>
                    <span>Audio</span>
                  </div>
                  <div className="speech-wave" aria-hidden="true">
                    <i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i>
                  </div>
                  <div className="metric-summary">
                    <div>
                      <h3>Speech</h3>
                      <p>Pacing &amp; pauses</p>
                    </div>
                    <strong>84</strong>
                  </div>
                </article>

                <article className="metric-card metric-voice">
                  <div className="metric-kicker">
                    <span>02</span>
                    <span>Voice</span>
                  </div>
                  <div className="voice-wave" aria-hidden="true">
                    <i></i><i></i><i></i><i></i><i></i><i></i><i></i>
                  </div>
                  <div className="metric-summary">
                    <div>
                      <h3>Voice</h3>
                      <p>Tone variation</p>
                    </div>
                    <strong>72</strong>
                  </div>
                </article>

                <article className="metric-card metric-presence">
                  <div className="metric-kicker">
                    <span>03</span>
                    <span>Vision</span>
                  </div>
                  <div className="presence-icon" aria-hidden="true">
                    <i></i><i></i><i></i>
                  </div>
                  <div className="metric-summary">
                    <div>
                      <h3>Presence</h3>
                      <p>Visual attention</p>
                    </div>
                    <strong>81</strong>
                  </div>
                </article>

                <article className="metric-card metric-content">
                  <div className="metric-kicker">
                    <span>04</span>
                    <span>Language</span>
                  </div>
                  <div className="content-lines" aria-hidden="true">
                    <i></i><i></i><i></i>
                  </div>
                  <div className="metric-summary">
                    <div>
                      <h3>Content</h3>
                      <p>Structure &amp; clarity</p>
                    </div>
                    <strong>76</strong>
                  </div>
                </article>
              </div>

              {/* Exact Session Card */}
              <article className="session-card" aria-label="Interview practice session analysis">
                <header className="session-heading">
                  <div>
                    <p>Session analysis</p>
                    <h3>Interview practice</h3>
                  </div>
                  <span className="analysis-status">
                    <i></i> Analyzed
                  </span>
                </header>

                <div
                  className="session-preview"
                  role="img"
                  aria-label="A visual attention preview from the analyzed session"
                >
                  <div className="preview-grid" aria-hidden="true"></div>
                  <div className="preview-person" aria-hidden="true">
                    <i></i>
                    <span></span>
                  </div>
                  <span className="preview-time">01:42 / 02:18</span>
                </div>

                <div className="timeline" aria-label="Session timeline">
                  <div className="timeline-track">
                    <i></i>
                    <i></i>
                    <i></i>
                  </div>
                  <div className="timeline-labels">
                    <span>00:32</span>
                    <span>01:08</span>
                    <span>01:42</span>
                  </div>
                </div>

                <div className="observed-signal">
                  <span className="signal-icon" aria-hidden="true">
                    ↗
                  </span>
                  <div>
                    <p>Observed signal</p>
                    <h4>Pace increased during your key point.</h4>
                    <span>Delivery became noticeably faster than the surrounding response.</span>
                  </div>
                </div>
              </article>
            </div>
          </div>
        </section>

        {/* ===================== ACTION SECTION (HOW IT WORKS) ===================== */}
        <section className="action-section" id="how-it-works" aria-labelledby="action-title">
          <div className="action-shell">
            <p className="action-eyebrow">From data to action</p>
            <h2 id="action-title">
              The useful part happens <span>after the analysis.</span>
            </h2>

            <ol className="action-steps">
              <li className="action-step">
                <span className="step-number">01</span>
                <span className="step-icon" aria-hidden="true">
                  ◉
                </span>
                <span className="step-copy">
                  <strong>Observe</strong>
                  <span>Record a real interaction.</span>
                </span>
              </li>
              <li className="action-arrow" aria-hidden="true">
                →
              </li>
              <li className="action-step">
                <span className="step-number">02</span>
                <span className="step-icon" aria-hidden="true">
                  ◇
                </span>
                <span className="step-copy">
                  <strong>Understand</strong>
                  <span>See where the signals changed.</span>
                </span>
              </li>
              <li className="action-arrow" aria-hidden="true">
                →
              </li>
              <li className="action-step">
                <span className="step-number">03</span>
                <span className="step-icon" aria-hidden="true">
                  ↗
                </span>
                <span className="step-copy">
                  <strong>Practice</strong>
                  <span>Get a focused next attempt.</span>
                </span>
              </li>
              <li className="action-return">
                <svg viewBox="0 0 1000 60" preserveAspectRatio="none" aria-hidden="true" focusable="false">
                  <path d="M850 0v20c0 12-8 20-20 20H170c-12 0-20-8-20-20V0M144 8 150 0l6 8"></path>
                </svg>
                <span>Record again and compare</span>
              </li>
            </ol>
          </div>
        </section>

        {/* ===================== AUDIENCES SECTION ===================== */}
        <section className="audience-section" id="audiences" aria-labelledby="audience-title">
          <div className="audience-shell">
            <header className="audience-heading">
              <div>
                <p className="audience-eyebrow">One platform</p>
                <h2 id="audience-title">
                  Different people.
                  <br />
                  <span>Different goals.</span>
                </h2>
              </div>
              <p>Commio adapts the depth of analysis to the way communication is being used.</p>
            </header>

            <div className="audience-grid">
              <article className="audience-card audience-individual">
                <div className="audience-meta">
                  <span>01</span>
                  <span>Individual</span>
                </div>
                <div className="audience-visual individual-visual">
                  <div className="individual-score">
                    <span>Communication</span>
                    <strong>78</strong>
                  </div>
                  <div className="mini-bars" aria-hidden="true">
                    <i></i><i></i><i></i><i></i>
                  </div>
                </div>
                <div className="audience-copy">
                  <h3>Build confidence.</h3>
                  <p>Practice interviews, presentations and everyday communication.</p>
                </div>
              </article>

              <article className="audience-card">
                <div className="audience-meta">
                  <span>02</span>
                  <span>Education</span>
                </div>
                <div className="audience-visual engagement-visual" aria-hidden="true">
                  <div className="engagement-arc"></div>
                  <div className="engagement-dots">
                    <i></i><i></i><i></i>
                  </div>
                </div>
                <div className="audience-copy">
                  <h3>Understand engagement.</h3>
                  <p>Track delivery, movement and vocal variation across full lectures.</p>
                </div>
              </article>

              <article className="audience-card">
                <div className="audience-meta">
                  <span>03</span>
                  <span>Business</span>
                </div>
                <div className="audience-visual criteria-visual" aria-hidden="true">
                  <div>
                    <i></i><span></span>
                  </div>
                  <div>
                    <i></i><span></span>
                  </div>
                  <div>
                    <i></i><span></span>
                  </div>
                </div>
                <div className="audience-copy">
                  <h3>Make evaluation consistent.</h3>
                  <p>Create scenarios, scoring criteria and organization-wide reporting.</p>
                </div>
              </article>
            </div>
          </div>
        </section>

        {/* ===================== PRIVACY / TRUST SECTION ===================== */}
        <section className="trust-section" id="privacy" aria-labelledby="trust-title">
          <div className="trust-shell">
            <div className="trust-copy">
              <p className="trust-eyebrow">Built with context</p>
              <h2 id="trust-title">
                More evidence. <span>Less guesswork.</span>
              </h2>
              <p>
                Commio is designed around explainable signals, anonymized reporting and configurable
                evaluation criteria, so feedback can be inspected rather than treated as a black
                box.
              </p>
            </div>

            <ol className="trust-points">
              <li>
                <span className="trust-number">01</span>
                <div>
                  <h3>Explainable scoring</h3>
                  <p>Understand what contributed to an evaluation.</p>
                </div>
              </li>
              <li>
                <span className="trust-number">02</span>
                <div>
                  <h3>Bias-aware evaluation</h3>
                  <p>Evaluation criteria can be reviewed and audited.</p>
                </div>
              </li>
              <li>
                <span className="trust-number">03</span>
                <div>
                  <h3>Your recordings</h3>
                  <p>Choose what you revisit and retain.</p>
                </div>
              </li>
            </ol>
          </div>
        </section>

        {/* ===================== FINAL CTA SECTION ===================== */}
        <section className="final-cta-section" id="start" aria-labelledby="final-cta-title">
          <div className="final-cta-content">
            <p className="final-cta-eyebrow">Communication, made visible</p>
            <h2 id="final-cta-title">
              See what your signals are <span>saying.</span>
            </h2>
            <p className="final-cta-description">
              Turn your next conversation into something you can actually learn from.
            </p>
            <Link className="final-cta-button" to="/signin">
              Start a practice <span aria-hidden="true">→</span>
            </Link>
          </div>
        </section>
      </main>
    </div>
  );
};
