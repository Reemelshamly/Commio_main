import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

export const PersonalRegister: React.FC = () => {
  const navigate = useNavigate();
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [consent, setConsent] = useState(false);

  const [errors, setErrors] = useState<Record<string, boolean>>({});
  const [isLoading, setIsLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const validate = () => {
    const errs: Record<string, boolean> = {};

    if (!firstName.trim()) errs.firstName = true;
    if (!lastName.trim()) errs.lastName = true;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errs.email = true;
    if (password.length < 8) errs.password = true;
    if (password !== confirmPassword || !confirmPassword) errs.confirmPassword = true;
    if (!consent) errs.consent = true;

    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;

    setIsLoading(true);
    setNotice(null);

    const payload = {
      firstName,
      lastName,
      email,
      password,
      role: "personal",
    };

    try {
      const res = await fetch("/api/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (res.ok) {
        const data = await res.json();
        sessionStorage.setItem("commioUser", JSON.stringify(data.user || payload));
        sessionStorage.setItem(
          "commioProfile",
          JSON.stringify({ fullName: `${firstName} ${lastName}` })
        );
        navigate("/dashboard");
        return;
      }
    } catch {
      // Fallback: mock account creation
    }

    setTimeout(() => {
      setIsLoading(false);
      sessionStorage.setItem("commioUser", JSON.stringify(payload));
      sessionStorage.setItem(
        "commioProfile",
        JSON.stringify({ fullName: `${firstName} ${lastName}` })
      );
      navigate("/dashboard");
    }, 1500);
  };

  return (
    <div className="auth-body">
      <header className="auth-header">
        <Link to="/" className="auth-logo" aria-label="Commio home">
          <img src="/logo.png" alt="Commio" className="site-logo" />
        </Link>
      </header>

      <main className="auth-wrap">
        <section className="card personal-card">
          <h1>Create Personal Account</h1>
          <p className="sub">
            Unlock instant acoustic modeling, recording studio sessions, and performance trend channels.
          </p>

          <form id="registerForm" noValidate onSubmit={handleSubmit}>
            <div className="grid">
              <div className={`field${errors.firstName ? " invalid" : ""}`}>
                <label htmlFor="firstName">First Name</label>
                <div className="input-wrap">
                  <input
                    type="text"
                    id="firstName"
                    autoComplete="given-name"
                    value={firstName}
                    onChange={(e) => {
                      setFirstName(e.target.value);
                      if (errors.firstName) setErrors({ ...errors, firstName: false });
                    }}
                  />
                </div>
                <p className="error">Please enter your first name</p>
              </div>

              <div className={`field${errors.lastName ? " invalid" : ""}`}>
                <label htmlFor="lastName">Last Name</label>
                <div className="input-wrap">
                  <input
                    type="text"
                    id="lastName"
                    autoComplete="family-name"
                    value={lastName}
                    onChange={(e) => {
                      setLastName(e.target.value);
                      if (errors.lastName) setErrors({ ...errors, lastName: false });
                    }}
                  />
                </div>
                <p className="error">Please enter your last name</p>
              </div>

              <div className={`field full${errors.email ? " invalid" : ""}`}>
                <label htmlFor="emailAddress">Email Address</label>
                <div className="input-wrap">
                  <input
                    type="email"
                    id="emailAddress"
                    autoComplete="email"
                    value={email}
                    onChange={(e) => {
                      setEmail(e.target.value);
                      if (errors.email) setErrors({ ...errors, email: false });
                    }}
                  />
                </div>
                <p className="error">Please enter a valid email address</p>
              </div>

              <div className={`field full${errors.password ? " invalid" : ""}`}>
                <label htmlFor="pw">Choose Password</label>
                <div className="input-wrap">
                  <input
                    type="password"
                    id="pw"
                    autoComplete="new-password"
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (errors.password) setErrors({ ...errors, password: false });
                    }}
                  />
                </div>
                <p className="error">Use at least 8 characters</p>
                <p className="password-status" id="passwordStatus">
                  {password.length >= 8 ? "Strong password" : "Use at least 8 characters"}
                </p>
              </div>

              <div className={`field full${errors.confirmPassword ? " invalid" : ""}`}>
                <label htmlFor="pw2">Confirm Password</label>
                <div className="input-wrap">
                  <input
                    type="password"
                    id="pw2"
                    autoComplete="new-password"
                    value={confirmPassword}
                    onChange={(e) => {
                      setConfirmPassword(e.target.value);
                      if (errors.confirmPassword) setErrors({ ...errors, confirmPassword: false });
                    }}
                  />
                </div>
                <p className="error">Passwords don't match</p>
              </div>
            </div>

            <div className={`field check${errors.consent ? " invalid" : ""}`}>
              <input
                type="checkbox"
                id="consent"
                checked={consent}
                onChange={(e) => {
                  setConsent(e.target.checked);
                  if (errors.consent) setErrors({ ...errors, consent: false });
                }}
              />
              <label htmlFor="consent">
                I agree to the transient acoustic processing terms and Commio privacy guidelines.
              </label>
            </div>

            <button
              type="submit"
              className={`btn-submit${isLoading ? " loading" : ""}`}
              id="submitBtn"
              disabled={isLoading}
            >
              <span className="spinner"></span>
              <span id="submitText">{isLoading ? "Creating Account..." : "Create Personal Account"}</span>
            </button>
          </form>

          <div className="divider">OR</div>

          <button type="button" className="btn-ghost" id="ssoBtn">
            Continue with Google
          </button>

          <p className="foot" style={{ marginTop: "22px" }}>
            Already registered? <Link to="/signin">Sign In</Link>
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
