import React from "react";
import { Link } from "react-router-dom";
import { PublicNavbar } from "../components/PublicNavbar";
import "../styles/style.css";
import "../styles/pricing.css";

export const Pricing: React.FC = () => {
  return (
    <div className="page">
      <PublicNavbar />

      <main className="pricing">
        <section className="pricing-hero" aria-labelledby="pricing-title">
          <p className="eyebrow">A place to grow into</p>
          <h1 id="pricing-title">
            More useful practice.
            <br />
            <span>Clear, simple pricing.</span>
          </h1>
          <p className="pricing-intro">
            Start with five guided analyses. Upgrade when you need unlimited practice,
            comparisons, or team-wide insights.
          </p>
        </section>

        <div className="plans-heading" id="plans">
          <div>
            <p className="eyebrow">Choose your plan</p>
            <h2>Built around your next step</h2>
          </div>
          <p>Every plan includes evidence-first analysis.</p>
        </div>

        <div className="plan-grid">
          <article className="plan personal">
            <div className="plan-topline">
              <span className="plan-index">01</span>
              <span className="plan-category">For individuals</span>
            </div>
            <h3 className="plan-name">Personal</h3>
            <div className="price">Free</div>
            <p className="desc">A private place to understand how you communicate.</p>
            <Link to="/personal-register" className="plan-btn">
              Begin
            </Link>
            <ul className="plan-features">
              <li>Five guided analyses each month</li>
              <li>Private practice</li>
              <li>Evidence-first feedback</li>
            </ul>
          </article>

          <article className="plan featured">
            <div className="plan-topline">
              <span className="plan-index">02</span>
              <span className="plan-category">For regular practice</span>
            </div>
            <h3 className="plan-name">Practice</h3>
            <div className="price">
              $18<small>/ month</small>
            </div>
            <p className="desc">More room to rehearse, compare, and improve.</p>
            <Link to="/personal-register" className="plan-btn">
              Choose Practice
            </Link>
            <ul className="plan-features">
              <li>Unlimited practice loops</li>
              <li>Comparisons and interview rehearsal</li>
              <li>Evidence-first feedback</li>
            </ul>
          </article>

          <article className="plan">
            <div className="plan-topline">
              <span className="plan-index">03</span>
              <span className="plan-category">For organizations</span>
            </div>
            <h3 className="plan-name">Teams</h3>
            <div className="price price-contact">Let’s talk</div>
            <p className="desc">Privacy-conscious insight for educators and organizations.</p>
            <Link to="/register-org" className="plan-btn">
              Contact us
            </Link>
            <ul className="plan-features">
              <li>Configurable evaluation criteria</li>
              <li>Privacy-conscious reporting</li>
              <li>Organization-wide insights</li>
            </ul>
          </article>
        </div>
      </main>
    </div>
  );
};
