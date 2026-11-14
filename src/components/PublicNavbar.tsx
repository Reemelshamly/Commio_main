import React, { useState } from "react";
import { Link } from "react-router-dom";

export const PublicNavbar: React.FC = () => {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  return (
    <header className="navbar">
      <Link to="/" className="logo">
        <img src="/logo.png" alt="Commio" className="site-logo" />
      </Link>

      <nav className={`nav-center${mobileMenuOpen ? " active" : ""}`}>
        <a href="/#how-it-works" onClick={() => setMobileMenuOpen(false)}>
          How it works
        </a>
        <a href="/#signals" onClick={() => setMobileMenuOpen(false)}>
          Signals
        </a>
        <a href="/#privacy" onClick={() => setMobileMenuOpen(false)}>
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
          aria-label="Open menu"
          onClick={() => setMobileMenuOpen((prev) => !prev)}
        >
          <span></span>
        </button>
      </div>
    </header>
  );
};
