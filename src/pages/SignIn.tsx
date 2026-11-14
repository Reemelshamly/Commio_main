import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";

export const SignIn: React.FC = () => {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<"personal" | "org">("personal");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [emailInvalid, setEmailInvalid] = useState(false);
  const [passwordInvalid, setPasswordInvalid] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const COPY = {
    personal: {
      label: "Authorized Email Address",
      foot: "New to Commio?",
      linkText: "Create account",
      linkHref: "/personal-register",
    },
    org: {
      label: "Organization Email Address",
      foot: "Setting up your team?",
      linkText: "Register organization",
      linkHref: "/register-org",
    },
  };

  const copy = COPY[activeTab];

  const validateEmail = (val: string) => {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(val);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice(null);

    let valid = true;
    if (!validateEmail(email)) {
      setEmailInvalid(true);
      valid = false;
    } else {
      setEmailInvalid(false);
    }

    if (!password.trim()) {
      setPasswordInvalid(true);
      valid = false;
    } else {
      setPasswordInvalid(false);
    }

    if (!valid) return;

    setIsLoading(true);

    try {
      // Check for live backend endpoint or fallback to simulated authentication
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, type: activeTab }),
      });

      if (res.ok) {
        const data = await res.json();
        sessionStorage.setItem("commioUser", JSON.stringify(data.user || { email, role: activeTab }));
        navigate(activeTab === "personal" ? "/dashboard" : "/org-dashboard");
        return;
      }
    } catch {
      // Fallback: mock login success after 1 second
    }

    setTimeout(() => {
      setIsLoading(false);
      sessionStorage.setItem(
        "commioUser",
        JSON.stringify({ email, role: activeTab })
      );
      navigate(activeTab === "personal" ? "/dashboard" : "/org-dashboard");
    }, 1200);
  };

  return (
    <div className="auth-body">
      <header className="auth-header">
        <Link to="/" className="auth-logo" aria-label="Commio home">
          <img src="/logo.png" alt="Commio" className="site-logo" />
        </Link>
      </header>

      <main className="auth-wrap">
        <section className="card">
          <h1>Access Your Workspace</h1>
          <p className="sub">
            Enter your credentials to load your active analysis matrices and coach indexes.
          </p>

          <div className="tabs" role="tablist">
            <button
              className={`tab${activeTab === "personal" ? " active" : ""}`}
              role="tab"
              id="tab-personal"
              aria-selected={activeTab === "personal"}
              onClick={() => {
                setActiveTab("personal");
                setNotice(null);
              }}
            >
              Personal Account
            </button>
            <button
              className={`tab${activeTab === "org" ? " active" : ""}`}
              role="tab"
              id="tab-org"
              aria-selected={activeTab === "org"}
              onClick={() => {
                setActiveTab("org");
                setNotice(null);
              }}
            >
              Organization Portal
            </button>
          </div>

          <form id="signinForm" noValidate onSubmit={handleSubmit}>
            <div className={`field${emailInvalid ? " invalid" : ""}`} id="emailField">
              <label htmlFor="email" id="emailLabel">
                {copy.label}
              </label>
              <div className="input-wrap">
                <input
                  type="email"
                  id="email"
                  autoComplete="email"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (emailInvalid) setEmailInvalid(false);
                  }}
                  required
                />
              </div>
              <p className="error">Please enter a valid email address</p>
            </div>

            <div className={`field${passwordInvalid ? " invalid" : ""}`} id="pwField">
              <div className="label-row">
                <label htmlFor="password">Password</label>
                <a href="#forgot" className="forgot" id="forgot" onClick={(e) => e.preventDefault()}>
                  Forgot Password?
                </a>
              </div>
              <div className="input-wrap">
                <input
                  type={showPassword ? "text" : "password"}
                  id="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (passwordInvalid) setPasswordInvalid(false);
                  }}
                  required
                />
                <button
                  type="button"
                  className="toggle-pw"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                >
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
              <p className="error">Please enter your password</p>
            </div>

            <button
              type="submit"
              className={`btn-submit${isLoading ? " loading" : ""}`}
              id="submitBtn"
              disabled={isLoading}
            >
              <span className="spinner"></span>
              <span id="submitText">{isLoading ? "Signing In..." : "Sign In"}</span>
            </button>
          </form>

          <div className="divider">OR</div>

          <p className="foot" id="foot">
            <span id="footText">{copy.foot} </span>
            <Link to={copy.linkHref} id="footLink">
              {copy.linkText}
            </Link>
          </p>

          {notice && (
            <p className="notice show" id="notice" role="status">
              {notice}
            </p>
          )}
        </section>
      </main>
    </div>
  );
};
