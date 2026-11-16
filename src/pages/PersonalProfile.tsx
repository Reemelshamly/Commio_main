import React, { useEffect, useState } from "react";
import { User, Mic, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { useTheme } from "../context/ThemeContext";
import { WorkspacePageLayout } from "../components/WorkspacePageLayout";

type ProfileValues = {
  name: string;
  email: string;
  role: string;
  company: string;
  microphone: string;
  noiseGate: number;
  echoCancellation: boolean;
};

const defaultProfile: ProfileValues = {
  name: "",
  email: "",
  role: "",
  company: "",
  microphone: "Default",
  noiseGate: 30,
  echoCancellation: true,
};

const readProfile = (): ProfileValues => {
  const saved = localStorage.getItem("commio_profile");
  if (!saved) return defaultProfile;
  try {
    const parsed: Partial<ProfileValues> = JSON.parse(saved);
    return { ...defaultProfile, ...parsed };
  } catch {
    return defaultProfile;
  }
};

export const PersonalProfile: React.FC = () => {
  const { theme } = useTheme();
  const [profile, setProfile] = useState<ProfileValues>(readProfile);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    localStorage.setItem("commio_profile", JSON.stringify(profile));
  }, [profile]);

  const update = (key: keyof ProfileValues, value: string | number | boolean) => {
    setProfile((current) => ({ ...current, [key]: value }));
    setSaved(false);
  };

  const handleSave = () => {
    localStorage.setItem("commio_profile", JSON.stringify(profile));
    setSaved(true);
  };

  return (
    <WorkspacePageLayout
      eyebrow="Account"
      title="Personal Profile"
      description="Manage your personal preferences, account details and acoustic calibration."
      headerAlign="left"
    >
      <section className="workspace-settings-card" aria-labelledby="account-title">
        <div className="workspace-settings-group">
          <div className="workspace-settings-title"><User size={17} /><h2 id="account-title">Account details</h2></div>
          <div className="workspace-setting-row">
            <div><strong>Full name</strong><span>Your display name across Commio.</span></div>
            <input className="workspace-select" value={profile.name} onChange={(e) => update("name", e.target.value)} placeholder="Jane Doe" aria-label="Full name" />
          </div>
          <div className="workspace-setting-row">
            <div><strong>Email</strong><span>Used for sign-in and reports.</span></div>
            <input className="workspace-select" value={profile.email} onChange={(e) => update("email", e.target.value)} placeholder="jane@example.com" aria-label="Email" />
          </div>
          <div className="workspace-setting-row">
            <div><strong>Target role</strong><span>Default role for practice sessions.</span></div>
            <input className="workspace-select" value={profile.role} onChange={(e) => update("role", e.target.value)} placeholder="Product Designer" aria-label="Target role" />
          </div>
          <div className="workspace-setting-row">
            <div><strong>Company</strong><span>Optional employer context.</span></div>
            <input className="workspace-select" value={profile.company} onChange={(e) => update("company", e.target.value)} placeholder="Acme Inc." aria-label="Company" />
          </div>
        </div>

        <div className="workspace-settings-group">
          <div className="workspace-settings-title"><Mic size={17} /><h2>Acoustic calibration</h2></div>
          <div className="workspace-setting-row">
            <div><strong>Microphone</strong><span>Select the input device for practice.</span></div>
            <select className="workspace-select" value={profile.microphone} onChange={(e) => update("microphone", e.target.value)} aria-label="Microphone">
              <option>Default</option><option>Built-in microphone</option><option>External microphone</option>
            </select>
          </div>
          <div className="workspace-setting-row">
            <div><strong>Noise gate</strong><span>Threshold for filtering background noise (0-100).</span></div>
            <input type="range" min={0} max={100} value={profile.noiseGate} onChange={(e) => update("noiseGate", Number(e.target.value))} aria-label="Noise gate" />
            <span className="workspace-settings-note">{profile.noiseGate}</span>
          </div>
          <div className="workspace-setting-row">
            <div><strong>Echo cancellation</strong><span>Reduce echo during live sessions.</span></div>
            <label className="workspace-switch">
              <input type="checkbox" checked={profile.echoCancellation} onChange={(e) => update("echoCancellation", e.target.checked)} aria-label="Echo cancellation" />
              <span aria-hidden="true" />
            </label>
          </div>
        </div>

        <div className="workspace-settings-group">
          <div className="workspace-settings-title"><ShieldCheck size={17} /><h2>Privacy</h2></div>
          <div className="workspace-setting-row">
            <div><strong>Theme</strong><span>Current appearance: {theme}.</span></div>
            <span className="workspace-settings-note">{theme}</span>
          </div>
        </div>

        <div className="workspace-settings-saved" role="status">
          <SlidersHorizontal size={15} /> Profile saved on this device.
        </div>
        <div style={{ marginTop: "16px" }}>
          <button type="button" className="workspace-button" onClick={handleSave}>Save profile</button>
          {saved && <span style={{ marginLeft: "12px", color: "#0bb796" }}>Saved</span>}
        </div>
      </section>
    </WorkspacePageLayout>
  );
};

export default PersonalProfile;
