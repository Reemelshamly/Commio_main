import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

export const OrgRegister: React.FC = () => {
  const navigate = useNavigate();
  const [fullName, setFullName] = useState("");
  const [workEmail, setWorkEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [orgName, setOrgName] = useState("");
  const [orgType, setOrgType] = useState("Technology & IT");
  const [orgSize, setOrgSize] = useState("1 - 50 Employees");
  const [useCase, setUseCase] = useState("Evaluate and develop client-facing communication channels");
  const [consent, setConsent] = useState(false);

  const [errors, setErrors] = useState<Record<string, boolean>>({});
  const [isLoading, setIsLoading] = useState(false);

  const validate = () => {
    const errs: Record<string, boolean> = {};

    if (!fullName.trim()) errs.fullName = true;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(workEmail)) errs.workEmail = true;
    if (password.length < 8) errs.password = true;
    if (password !== confirmPassword || !confirmPassword) errs.confirmPassword = true;
    if (!orgName.trim()) errs.orgName = true;
    if (!consent) errs.consent = true;

    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;

    setIsLoading(true);

    const payload = {
      fullName,
      workEmail,
      password,
      orgName,
      orgType,
      orgSize,
      useCase,
      role: "organization",
    };

    try {
      const res = await fetch("/api/auth/register-org", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (res.ok) {
        const data = await res.json();
        sessionStorage.setItem("commioUser", JSON.stringify(data.user || payload));
        sessionStorage.setItem("commioProfile", JSON.stringify({ fullName, orgName }));
        navigate("/org-dashboard");
        return;
      }
    } catch {
      // Fallback
    }

    setTimeout(() => {
      setIsLoading(false);
      sessionStorage.setItem("commioUser", JSON.stringify(payload));
      sessionStorage.setItem("commioProfile", JSON.stringify({ fullName, orgName }));
      navigate("/org-dashboard");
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
        <section className="card" style={{ maxWidth: "520px" }}>
          <h1>Register Organization</h1>
          <p className="sub">
            Configure multi-tenant communication rubrics and manage workforce development at scale.
          </p>

          <form id="registerForm" noValidate onSubmit={handleSubmit}>
            <div className="grid">
              <div className={`field${errors.fullName ? " invalid" : ""}`}>
                <label htmlFor="fullName">Full Name</label>
                <div className="input-wrap">
                  <input
                    type="text"
                    id="fullName"
                    autoComplete="name"
                    value={fullName}
                    onChange={(e) => {
                      setFullName(e.target.value);
                      if (errors.fullName) setErrors({ ...errors, fullName: false });
                    }}
                  />
                </div>
                <p className="error">Please enter your full name</p>
              </div>

              <div className={`field${errors.workEmail ? " invalid" : ""}`}>
                <label htmlFor="workEmail">Work Email Address</label>
                <div className="input-wrap">
                  <input
                    type="email"
                    id="workEmail"
                    autoComplete="email"
                    value={workEmail}
                    onChange={(e) => {
                      setWorkEmail(e.target.value);
                      if (errors.workEmail) setErrors({ ...errors, workEmail: false });
                    }}
                  />
                </div>
                <p className="error">Please enter a valid work email address</p>
              </div>

              <div className={`field${errors.password ? " invalid" : ""}`}>
                <label htmlFor="pw">Password</label>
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
              </div>

              <div className={`field${errors.confirmPassword ? " invalid" : ""}`}>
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

              <div className={`field full${errors.orgName ? " invalid" : ""}`}>
                <label htmlFor="orgName">Organization Name</label>
                <div className="input-wrap">
                  <input
                    type="text"
                    id="orgName"
                    autoComplete="organization"
                    value={orgName}
                    onChange={(e) => {
                      setOrgName(e.target.value);
                      if (errors.orgName) setErrors({ ...errors, orgName: false });
                    }}
                  />
                </div>
                <p className="error">Please enter your organization name</p>
              </div>

              <div className="field">
                <label htmlFor="orgType">Organization Type</label>
                <select id="orgType" value={orgType} onChange={(e) => setOrgType(e.target.value)}>
                  <option>Technology &amp; IT</option>
                  <option>Financial Services</option>
                  <option>Healthcare</option>
                  <option>Education</option>
                  <option>Retail &amp; Consumer</option>
                  <option>Other</option>
                </select>
              </div>

              <div className="field">
                <label htmlFor="orgSize">Organization Size</label>
                <select id="orgSize" value={orgSize} onChange={(e) => setOrgSize(e.target.value)}>
                  <option>1 - 50 Employees</option>
                  <option>51 - 200 Employees</option>
                  <option>201 - 500 Employees</option>
                  <option>500 - 1,000 Employees</option>
                  <option>1,000+ Employees</option>
                </select>
              </div>

              <div className="field full">
                <label htmlFor="useCase">Primary Use Case</label>
                <select id="useCase" value={useCase} onChange={(e) => setUseCase(e.target.value)}>
                  <option>Evaluate and develop client-facing communication channels</option>
                  <option>Coach internal team communication</option>
                  <option>Prepare leaders for presentations</option>
                  <option>Onboard and train new hires</option>
                </select>
              </div>
            </div>

            <div className={`field check${errors.consent ? " invalid" : ""}`} id="consentField">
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
                I confirm that I have administrative rights to create this corporate telemetry profile.
              </label>
            </div>

            <button
              type="submit"
              className={`btn-submit${isLoading ? " loading" : ""}`}
              id="submitBtn"
              disabled={isLoading}
            >
              <span className="spinner"></span>
              <span id="submitText">{isLoading ? "Creating Portal..." : "Create Organization Portal"}</span>
            </button>
          </form>

          <div className="divider">OR</div>

          <button type="button" className="btn-ghost" id="ssoBtn">
            Register with Enterprise Google SSO
          </button>

          <p className="foot" style={{ marginTop: "22px" }}>
            Already have an organization workspace? <Link to="/signin">Sign In</Link>
          </p>

          <p className="notice" id="notice" role="status"></p>
        </section>
      </main>
    </div>
  );
};
