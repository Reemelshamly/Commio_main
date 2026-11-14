import React, { useEffect, useState } from "react";
import { Check, ChevronRight, LockKeyhole, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { useTheme } from "../context/ThemeContext";
import { WorkspacePageLayout } from "../components/WorkspacePageLayout";

type SettingKey = "notifications" | "sound" | "autoplay" | "analytics" | "voiceTraining";
type SettingValues = Record<SettingKey, boolean>;

const defaultSettings: SettingValues = {
  notifications: true,
  sound: true,
  autoplay: true,
  analytics: true,
  voiceTraining: false,
};

const readSettings = (): SettingValues => {
  const saved = localStorage.getItem("commio_preferences");
  if (!saved) return defaultSettings;
  try {
    const parsed: Partial<SettingValues> = JSON.parse(saved);
    return { ...defaultSettings, ...parsed };
  } catch {
    return defaultSettings;
  }
};

export const Settings: React.FC = () => {
  const { theme, setTheme } = useTheme();
  const [settings, setSettings] = useState<SettingValues>(readSettings);
  const [language, setLanguage] = useState(() => localStorage.getItem("commio_language") || "English");

  useEffect(() => {
    localStorage.setItem("commio_preferences", JSON.stringify(settings));
  }, [settings]);

  useEffect(() => {
    localStorage.setItem("commio_language", language);
  }, [language]);

  const toggleSetting = (key: SettingKey) => {
    setSettings((current) => ({ ...current, [key]: !current[key] }));
  };

  const renderToggle = (key: SettingKey, label: string, description: string) => (
    <div className="workspace-setting-row" key={key}>
      <div><strong>{label}</strong><span>{description}</span></div>
      <label className="workspace-switch">
        <input type="checkbox" checked={settings[key]} onChange={() => toggleSetting(key)} aria-label={label} />
        <span aria-hidden="true" />
      </label>
    </div>
  );

  return (
    <WorkspacePageLayout
      eyebrow="Personal preferences"
      title="Settings"
      description="Manage your Commio experience and account."
    >
      <section className="workspace-settings-card" aria-labelledby="account-settings-title">
        <div className="workspace-settings-group">
          <div className="workspace-settings-title"><LockKeyhole size={17} /><h2 id="account-settings-title">Account</h2></div>
          <div className="workspace-setting-row">
            <div><strong>Password</strong><span>Password changes are not connected in this frontend yet.</span></div>
            <span className="workspace-settings-note">Not connected <ChevronRight size={16} /></span>
          </div>
          <div className="workspace-setting-row">
            <div><strong>Security</strong><span>Account security controls are not connected in this frontend yet.</span></div>
            <span className="workspace-settings-note">Not connected</span>
          </div>
        </div>

        <div className="workspace-settings-group">
          <div className="workspace-settings-title"><SlidersHorizontal size={17} /><h2>Preferences</h2></div>
          <div className="workspace-setting-row">
            <div><strong>Language</strong><span>Choose the language used for your Commio experience.</span></div>
            <select className="workspace-select" value={language} onChange={(event) => setLanguage(event.target.value)} aria-label="Language">
              <option>English</option><option>Spanish</option><option>French</option><option>German</option><option>Arabic</option>
            </select>
          </div>
          <div className="workspace-setting-row">
            <div><strong>Theme</strong><span>Choose a light or dark appearance.</span></div>
            <select className="workspace-select" value={theme} onChange={(event) => setTheme(event.target.value === "Dark" ? "Dark" : "Light")} aria-label="Theme">
              <option value="Light">Light</option><option value="Dark">Dark</option>
            </select>
          </div>
          {renderToggle("notifications", "Notifications", "Get reminders and updates about your practice.")}
          {renderToggle("sound", "Sound effects", "Play interface sounds where available.")}
          {renderToggle("autoplay", "Auto-play feedback", "Automatically play feedback after a practice session.")}
        </div>

        <div className="workspace-settings-group">
          <div className="workspace-settings-title"><ShieldCheck size={17} /><h2>Privacy &amp; Data</h2></div>
          {renderToggle("analytics", "Product analytics", "Share anonymous usage data to help improve Commio.")}
          {renderToggle("voiceTraining", "Voice model improvement", "Allow voice clips to be used to improve personalized feedback.")}
          <div className="workspace-setting-row">
            <div><strong>Recording permissions</strong><span>Microphone and camera access are requested by your browser when needed.</span></div>
            <span className="workspace-settings-note">Browser controlled <ChevronRight size={16} /></span>
          </div>
        </div>

        <div className="workspace-settings-saved" role="status"><Check size={15} /> Preferences are saved on this device.</div>
      </section>
    </WorkspacePageLayout>
  );
};
