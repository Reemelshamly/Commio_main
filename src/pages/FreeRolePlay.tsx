import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Camera,
  Check,
  CircleHelp,
  Download,
  Edit3,
  Headphones,
  Lightbulb,
  LoaderCircle,
  Mic,
  MicOff,
  Plus,
  Save,
  ShieldCheck,
  Sparkles,
  Trash2,
  Video,
  X,
} from 'lucide-react';
import { Toaster, toast } from 'sonner';
import { Sidebar } from '../components/Sidebar';
import { BackgroundWaves } from '../components/BackgroundWaves';
import {
  analyzeRolePlay,
  generateRolePlayGuidance,
  generateScenario,
  sendRolePlayTurn,
  type RolePlayGuidance,
  type RolePlayReport,
  type RolePlayScenario,
  type RolePlayTurn,
  type RolePlayVideoMetrics,
} from '../lib/ai/role-play-client';
import { LiveFrameAnalyzer, type VideoFrameMetrics } from '../lib/video-analysis';
import {
  deleteRolePlayScenario,
  listRolePlayScenarios,
  listRolePlaySessions,
  saveRolePlayScenario,
  saveRolePlaySession,
  type SavedRolePlayScenario,
  type SavedRolePlaySession,
} from '../lib/personal-role-plays';
import '../styles/free-role-play.css';

type PageView = 'setup' | 'library';
type FlowStep = 'describe' | 'review' | 'guidance' | 'session' | 'report';
type InteractionFormat = 'audio' | 'video';

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  0: { transcript: string };
}

interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

function getSpeechRecognition(): SpeechRecognitionConstructor | undefined {
  const browserWindow = window as Window & {
    SpeechRecognition?: SpeechRecognitionConstructor;
    webkitSpeechRecognition?: SpeechRecognitionConstructor;
  };
  return browserWindow.SpeechRecognition || browserWindow.webkitSpeechRecognition;
}

function scenarioName(scenario: RolePlayScenario): string {
  return scenario.situationDescription.slice(0, 60).trim() || scenario.simulatedPersonRole;
}

function speechLanguage(language: string | undefined): string {
  const normalized = language?.toLowerCase() || '';
  if (normalized.includes('egyptian')) return 'ar-EG';
  if (normalized.includes('arabic')) return 'ar';
  return 'en-US';
}

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? 'Date unavailable'
    : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

function scrollToLatest(element: HTMLDivElement | null): void {
  if (!element) return;
  const behavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
  element.scrollTo({ top: element.scrollHeight, behavior });
}

function summarizeVideoSamples(samples: VideoFrameMetrics[]): RolePlayVideoMetrics | undefined {
  if (samples.length < 6) return undefined;
  const visible = samples.filter((sample) => sample.faceVisible && sample.faceConfidence >= 0.2);
  const average = (values: number[]) =>
    values.length
      ? Math.round(values.reduce((total, value) => total + value, 0) / values.length)
      : undefined;
  return {
    sampleCount: samples.length,
    faceDetectionRate: Math.round((visible.length / samples.length) * 100),
    averageEyeContactEstimate: visible.length >= 6
      ? average(visible.map((sample) => sample.eyeContactScore))
      : undefined,
    averagePostureEstimate: visible.length >= 6
      ? average(visible.map((sample) => sample.postureScore))
      : undefined,
    averageLightingEstimate: average(samples.map((sample) => sample.luma)),
  };
}

function downloadReport(session: SavedRolePlaySession, detailed: boolean): void {
  const report = session.report;
  const content = [
    detailed ? 'COMMIO ROLE-PLAY REPORT' : 'ROLE-PLAY SUMMARY',
    `Scenario: ${session.scenarioName}`,
    `Date: ${formatDate(session.createdAt)}`,
    `Format: ${session.interactionFormat}`,
    `Objective: ${session.scenario.practiceObjective}`,
    `Outcome: ${report.objectiveOutcome}`,
    '',
    report.overview,
    '',
    'Why this outcome',
    report.outcomeReason,
    '',
    'Strengths',
    ...report.strengths.map((item) => `- ${item}`),
    '',
    'Areas to improve',
    ...report.improvements.map((item) => `- ${item}`),
    '',
    ...(detailed
      ? [
          'Conversation evidence',
          ...report.evidence.map((item) => `- "${item.quote}" — ${item.observation}`),
          '',
          'Alternative responses',
          ...report.alternativeResponses.map(
            (item) => `- Original: ${item.original}\n  Alternative: ${item.alternative}\n  Why: ${item.whyItMayWork}`,
          ),
          '',
          'Recommendations',
          ...report.recommendations.map((item) => `- ${item}`),
          '',
          'Transcript',
          ...session.transcript.map((turn) => `${turn.role === 'user' ? 'You' : 'Simulated person'}: ${turn.content}`),
        ]
      : [
          'Recommendations',
          ...report.recommendations.slice(0, 3).map((item) => `- ${item}`),
        ]),
    '',
    'This report uses conversation transcript evidence. It does not provide unsupported numerical or visual scores.',
  ].join('\n');
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `${session.scenarioName.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-role-play-${detailed ? 'detailed' : 'summary'}.txt`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function FreeRolePlay() {
  const navigate = useNavigate();
  const [pageView, setPageView] = useState<PageView>('setup');
  const [step, setStep] = useState<FlowStep>('describe');
  const [setupConversation, setSetupConversation] = useState<RolePlayTurn[]>([]);
  const [setupInput, setSetupInput] = useState('');
  const [scenario, setScenario] = useState<RolePlayScenario | null>(null);
  const [scenarioId, setScenarioId] = useState('');
  const [scenarioNameInput, setScenarioNameInput] = useState('');
  const [saveScenario, setSaveScenario] = useState(true);
  const [guidance, setGuidance] = useState<RolePlayGuidance | null>(null);
  const [format, setFormat] = useState<InteractionFormat>('video');
  const [transcript, setTranscript] = useState<RolePlayTurn[]>([]);
  const [answer, setAnswer] = useState('');
  const [report, setReport] = useState<RolePlayReport | null>(null);
  const [savedSession, setSavedSession] = useState<SavedRolePlaySession | null>(null);
  const [scenarios, setScenarios] = useState<SavedRolePlayScenario[]>([]);
  const [sessions, setSessions] = useState<SavedRolePlaySession[]>([]);
  const [selectedScenario, setSelectedScenario] = useState<SavedRolePlayScenario | null>(null);
  const [loading, setLoading] = useState(false);
  const [isListening, setIsListening] = useState(false);
  const [error, setError] = useState('');
  const [mediaStream, setMediaStream] = useState<MediaStream | null>(null);
  const [microphoneReady, setMicrophoneReady] = useState(false);
  const [microphoneMuted, setMicrophoneMuted] = useState(false);
  const [cameraEnabled, setCameraEnabled] = useState(true);
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const setupInputRef = useRef<HTMLTextAreaElement>(null);
  const setupConversationRef = useRef<HTMLDivElement>(null);
  const conversationRef = useRef<HTMLDivElement>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const videoSamplesRef = useRef<VideoFrameMetrics[]>([]);
  const cameraEnabledRef = useRef(true);
  const progressStep = step === 'describe'
    ? 0
    : step === 'review' || step === 'guidance'
      ? 1
      : step === 'session'
        ? 2
        : 3;

  const refreshLibrary = async () => {
    try {
      const [savedScenarios, savedSessions] = await Promise.all([
        listRolePlayScenarios(),
        listRolePlaySessions(),
      ]);
      setScenarios(savedScenarios);
      setSessions(savedSessions);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load saved role-plays.');
    }
  };

  useEffect(() => {
    void refreshLibrary();
  }, []);

  useEffect(() => {
    if (videoRef.current && mediaStream) videoRef.current.srcObject = mediaStream;
  }, [mediaStream, step]);

  useEffect(() => {
    scrollToLatest(setupConversationRef.current);
  }, [setupConversation]);

  useEffect(() => {
    scrollToLatest(conversationRef.current);
  }, [transcript]);

  useEffect(() => {
    if (step !== 'session' || format !== 'video' || !mediaStream) return;
    const video = videoRef.current;
    const canvas = canvasRef.current;
    const context = canvas?.getContext('2d', { willReadFrequently: true });
    if (!video || !canvas || !context) return;
    const analyzer = new LiveFrameAnalyzer();
    videoSamplesRef.current = [];
    canvas.width = 160;
    canvas.height = 90;
    const interval = window.setInterval(() => {
      if (!cameraEnabledRef.current || video.readyState < 2) return;
      try {
        context.drawImage(video, 0, 0, canvas.width, canvas.height);
        videoSamplesRef.current.push(analyzer.update(context.getImageData(0, 0, canvas.width, canvas.height)));
      } catch (reason) {
        console.warn('[Free Role Play] Could not analyze a camera frame.', reason);
      }
    }, 700);
    return () => window.clearInterval(interval);
  }, [format, mediaStream, step]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
      mediaStream?.getTracks().forEach((track) => track.stop());
      window.speechSynthesis?.cancel();
    };
  }, [mediaStream]);

  const clearMedia = () => {
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    mediaStream?.getTracks().forEach((track) => track.stop());
    setMediaStream(null);
    setMicrophoneReady(false);
    setMicrophoneMuted(false);
    setCameraEnabled(true);
    cameraEnabledRef.current = true;
    setIsListening(false);
    window.speechSynthesis?.cancel();
  };

  const showError = (reason: unknown, fallback: string) => {
    setError(reason instanceof Error ? reason.message : fallback);
  };

  const submitSetup = async () => {
    const message = setupInput.trim();
    if (!message) return;
    setLoading(true);
    setError('');
    const history = setupConversation;
    const nextHistory: RolePlayTurn[] = [...history, { role: 'user', content: message }];
    try {
      const result = await generateScenario(
        history.length ? undefined : message,
        history.length ? nextHistory : history,
      );
      setSetupConversation(nextHistory);
      setSetupInput('');
      if (result.type === 'clarification' && result.question) {
        setSetupConversation([...nextHistory, { role: 'assistant', content: result.question }]);
      } else if (result.scenario) {
        const generated = result.scenario;
        setScenario(generated);
        setScenarioId(crypto.randomUUID());
        setScenarioNameInput(scenarioName(generated));
        setSaveScenario(true);
        setStep('review');
      } else {
        throw new Error('The scenario setup response was incomplete.');
      }
    } catch (reason) {
      showError(reason, 'Could not continue scenario setup.');
    } finally {
      setLoading(false);
    }
  };

  const updateScenario = <K extends keyof RolePlayScenario>(
    key: K,
    value: RolePlayScenario[K],
  ) => setScenario((current) => current ? { ...current, [key]: value } : current);

  const persistScenario = async (): Promise<void> => {
    if (!scenario || !scenarioId) throw new Error('Review the scenario before saving it.');
    await saveRolePlayScenario({
      id: scenarioId,
      name: scenarioNameInput.trim() || scenarioName(scenario),
      scenario,
    });
    await refreshLibrary();
  };

  const requestGuidance = async () => {
    if (!scenario) return;
    setLoading(true);
    setError('');
    try {
      if (saveScenario) await persistScenario();
      const result = await generateRolePlayGuidance(scenario);
      setGuidance(result.guidance);
      setStep('guidance');
    } catch (reason) {
      showError(reason, 'Could not generate preparation guidance.');
    } finally {
      setLoading(false);
    }
  };

  const speak = (text: string) => {
    if (!window.speechSynthesis) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = speechLanguage(scenario?.language);
    utterance.rate = 0.96;
    window.speechSynthesis.speak(utterance);
  };

  const startSession = async () => {
    if (!scenario) return;
    setLoading(true);
    setError('');
    try {
      if (saveScenario) await persistScenario();
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: true,
        video: format === 'video',
      });
      setMediaStream(stream);
      setMicrophoneReady(true);
      setMicrophoneMuted(false);
      setCameraEnabled(format === 'video');
      cameraEnabledRef.current = format === 'video';
      const result = await sendRolePlayTurn(
        scenario,
        [],
        'Begin the conversation as the simulated person, naturally raising the situation.',
      );
      const opening: RolePlayTurn[] = [{ role: 'assistant', content: result.reply }];
      setAnswer('');
      setReport(null);
      setSavedSession(null);
      setTranscript(opening);
      videoSamplesRef.current = [];
      setStep('session');
      speak(result.reply);
    } catch (reason) {
      clearMedia();
      showError(
        reason,
        'Could not access your camera or microphone. Check browser permissions and try again.',
      );
    } finally {
      setLoading(false);
    }
  };

  const startVoiceInput = () => {
    if (microphoneMuted) {
      toast.error('Unmute your microphone before using speech input.');
      return;
    }
    const SpeechRecognition = getSpeechRecognition();
    if (!SpeechRecognition) {
      toast.error('Speech input is not supported in this browser. Type your response instead.');
      return;
    }
    const recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.lang = speechLanguage(scenario?.language);
    recognition.onresult = (event) => {
      const spoken = Array.from({ length: event.results.length }, (_, index) => event.results[index])
        .filter((item) => item.isFinal)
        .map((item) => item[0].transcript)
        .join(' ')
        .trim();
      if (spoken) setAnswer((current) => `${current}${current ? ' ' : ''}${spoken}`);
    };
    recognition.onerror = () => {
      setIsListening(false);
      toast.error('Speech input stopped. Please try again or type your response.');
    };
    recognition.onend = () => setIsListening(false);
    recognitionRef.current = recognition;
    setIsListening(true);
    recognition.start();
  };

  const toggleMicrophone = () => {
    const nextMuted = !microphoneMuted;
    mediaStream?.getAudioTracks().forEach((track) => {
      track.enabled = !nextMuted;
    });
    if (nextMuted) recognitionRef.current?.stop();
    setMicrophoneMuted(nextMuted);
    setIsListening(false);
  };

  const toggleCamera = () => {
    const nextEnabled = !cameraEnabled;
    mediaStream?.getVideoTracks().forEach((track) => {
      track.enabled = nextEnabled;
    });
    cameraEnabledRef.current = nextEnabled;
    setCameraEnabled(nextEnabled);
  };

  const sendAnswer = async () => {
    const message = answer.trim();
    if (!scenario || !message || loading) return;
    const history = [...transcript, { role: 'user' as const, content: message }];
    setTranscript(history);
    setAnswer('');
    setLoading(true);
    setError('');
    try {
      const result = await sendRolePlayTurn(scenario, transcript, message);
      const nextTranscript = [...history, { role: 'assistant' as const, content: result.reply }];
      setTranscript(nextTranscript);
      speak(result.reply);
    } catch (reason) {
      setTranscript(transcript);
      setAnswer(message);
      showError(reason, 'Could not continue the role-play.');
    } finally {
      setLoading(false);
    }
  };

  const finishSession = async () => {
    if (!scenario || transcript.filter((turn) => turn.role === 'user').length === 0) {
      setError('Respond at least once before ending so Commio can review the conversation.');
      return;
    }
    setLoading(true);
    setError('');
    recognitionRef.current?.stop();
    setIsListening(false);
    window.speechSynthesis?.cancel();
    try {
      const videoMetrics = format === 'video' ? summarizeVideoSamples(videoSamplesRef.current) : undefined;
      const result = await analyzeRolePlay(scenario, transcript, format, videoMetrics);
      const session = await saveRolePlaySession({
        id: crypto.randomUUID(),
        scenarioId,
        scenarioName: scenarioNameInput.trim() || scenarioName(scenario),
        scenario,
        interactionFormat: format,
        transcript,
        report: result.report,
        createdAt: new Date().toISOString(),
      });
      setReport(result.report);
      setSavedSession(session);
      setStep('report');
      clearMedia();
      await refreshLibrary();
    } catch (reason) {
      showError(reason, 'Could not generate the role-play report.');
    } finally {
      setLoading(false);
    }
  };

  const loadScenario = (saved: SavedRolePlayScenario) => {
    setScenario(saved.scenario);
    setScenarioId(saved.id);
    setScenarioNameInput(saved.name);
    setSaveScenario(true);
    setSelectedScenario(saved);
    setStep('review');
    setPageView('setup');
    setError('');
  };

  const startNew = () => {
    clearMedia();
    setSetupConversation([]);
    setSetupInput('');
    setScenario(null);
    setScenarioId('');
    setScenarioNameInput('');
    setGuidance(null);
    setTranscript([]);
    setAnswer('');
    setReport(null);
    setSavedSession(null);
    setSelectedScenario(null);
    setStep('describe');
    setPageView('setup');
    setError('');
  };

  const startFromLibrary = async (saved: SavedRolePlayScenario) => {
    setScenario(saved.scenario);
    setScenarioId(saved.id);
    setScenarioNameInput(saved.name);
    setSaveScenario(true);
    setSelectedScenario(saved);
    setFormat('video');
    setError('');
    setPageView('setup');
    setStep('review');
  };

  const duplicateScenario = async (saved: SavedRolePlayScenario) => {
    const duplicateName = window.prompt('Name your copied scenario', `${saved.name} (copy)`);
    if (!duplicateName?.trim()) return;
    try {
      await saveRolePlayScenario({
        id: crypto.randomUUID(),
        name: duplicateName.trim(),
        scenario: saved.scenario,
      });
      await refreshLibrary();
      toast.success('Scenario duplicated.');
    } catch (reason) {
      showError(reason, 'Could not duplicate the scenario.');
    }
  };

  const removeScenario = async (saved: SavedRolePlayScenario) => {
    if (!window.confirm(`Delete "${saved.name}"? Previous sessions and reports will be kept.`)) return;
    try {
      await deleteRolePlayScenario(saved.id);
      if (selectedScenario?.id === saved.id) setSelectedScenario(null);
      await refreshLibrary();
      toast.success('Scenario deleted. Past reports remain in your history.');
    } catch (reason) {
      showError(reason, 'Could not delete the scenario.');
    }
  };

  const openSavedReport = (session: SavedRolePlaySession) => {
    setSavedSession(session);
    setScenario(session.scenario);
    setScenarioId(session.scenarioId);
    setScenarioNameInput(session.scenarioName);
    setTranscript(session.transcript);
    setReport(session.report);
    setFormat(session.interactionFormat);
    setStep('report');
    setPageView('setup');
    setError('');
  };

  return (
    <div className="app free-role-play-app">
      <BackgroundWaves />
      <Sidebar />
      <main className="main">
        <div className="content workspace-content free-role-play-content">
          <Toaster richColors position="top-center" />
          <header className="free-role-play-header">
            <div>
              <span className="eyebrow">PERSONAL COMMUNICATION PRACTICE</span>
              <h1>Free Role Play</h1>
              <p>Practice a real conversation, explore your approach, and review evidence-based feedback.</p>
            </div>
            {step !== 'session'
              && !(pageView === 'setup' && step === 'describe' && !setupConversation.length && !setupInput.trim())
              && (
              <button className="role-play-secondary-btn" type="button" onClick={startNew}>
                <Plus size={16} /> New scenario
              </button>
              )}
          </header>

          <nav className="role-play-tabs" aria-label="Free Role Play views">
            <button
              type="button"
              className={pageView === 'setup' ? 'active' : ''}
              aria-current={pageView === 'setup' ? 'page' : undefined}
              onClick={() => setPageView('setup')}
            >
              <Sparkles size={16} /> Setup new role-play
            </button>
            <button
              type="button"
              className={pageView === 'library' ? 'active' : ''}
              aria-current={pageView === 'library' ? 'page' : undefined}
              onClick={() => {
                setPageView('library');
                setStep('describe');
                void refreshLibrary();
              }}
            >
              <BookOpen size={16} /> My scenarios &amp; reports
              <span>{scenarios.length + sessions.length}</span>
            </button>
          </nav>

          {pageView === 'setup' && (
            <nav className="role-play-progress" aria-label="Role-play progress">
              <ol>
                {['Describe', 'Review', 'Practice'].map((label, index) => {
                  const isComplete = step === 'report' || index < progressStep;
                  const isCurrent = step !== 'report' && index === progressStep;
                  return (
                    <li
                      className={`role-play-progress-step${isComplete ? ' is-complete' : ''}${isCurrent ? ' is-current' : ''}`}
                      key={label}
                      aria-current={isCurrent ? 'step' : undefined}
                    >
                      <span className="role-play-progress-marker" aria-hidden="true">
                        {isComplete ? <Check size={13} /> : index + 1}
                      </span>
                      <span>{label}</span>
                    </li>
                  );
                })}
              </ol>
            </nav>
          )}

          {error && <div className="role-play-error" role="alert">{error}</div>}

          {pageView === 'library' ? (
            <div className="role-play-library">
              <section className="role-play-library-section">
                <div className="role-play-section-heading">
                  <div>
                    <span className="eyebrow">REUSABLE PRACTICE</span>
                    <h2>My Scenarios</h2>
                  </div>
                  <button className="role-play-primary-btn" type="button" onClick={startNew}>
                    <Plus size={16} /> Create scenario
                  </button>
                </div>
                {scenarios.length ? (
                  <div className="role-play-scenario-grid">
                    {scenarios.map((saved) => {
                      const priorSessions = sessions.filter((session) => session.scenarioId === saved.id);
                      return (
                        <article className="role-play-scenario-card" key={saved.id}>
                          <div className="role-play-card-top">
                            <span className="role-play-card-icon"><Sparkles size={19} /></span>
                            <span className="role-play-updated">{formatDate(saved.updatedAt)}</span>
                          </div>
                          <h3>{saved.name}</h3>
                          <p>{saved.scenario.situationDescription}</p>
                          <div className="role-play-card-meta">
                            <span>{saved.scenario.simulatedPersonRole}</span>
                            <span>{saved.scenario.difficulty}</span>
                            <span>{priorSessions.length} {priorSessions.length === 1 ? 'attempt' : 'attempts'}</span>
                          </div>
                          <div className="role-play-card-actions">
                            <button type="button" onClick={() => void startFromLibrary(saved)}>Start role-play</button>
                            <button type="button" aria-label={`Edit ${saved.name}`} onClick={() => loadScenario(saved)}><Edit3 size={15} /></button>
                            <button type="button" aria-label={`Duplicate ${saved.name}`} onClick={() => void duplicateScenario(saved)}><Plus size={15} /></button>
                            <button type="button" aria-label={`Delete ${saved.name}`} onClick={() => void removeScenario(saved)}><Trash2 size={15} /></button>
                          </div>
                          {priorSessions.length > 0 && (
                            <div className="role-play-prior-sessions">
                              <strong>Previous sessions</strong>
                              {priorSessions.slice(0, 3).map((session) => (
                                <button key={session.id} type="button" onClick={() => openSavedReport(session)}>
                                  <span>{formatDate(session.createdAt)}</span>
                                  <span>{session.report.objectiveOutcome} · Review report</span>
                                </button>
                              ))}
                            </div>
                          )}
                        </article>
                      );
                    })}
                  </div>
                ) : (
                  <div className="role-play-empty">
                    <BookOpen size={25} />
                    <h3>No saved scenarios yet</h3>
                    <p>Create a scenario and save it to reuse the setup for future role-play sessions.</p>
                  </div>
                )}
              </section>
              <section className="role-play-library-section">
                <div className="role-play-section-heading">
                  <div>
                    <span className="eyebrow">SESSION HISTORY</span>
                    <h2>Past Sessions &amp; Reports</h2>
                  </div>
                </div>
                {sessions.length ? (
                  <div className="role-play-session-list">
                    {sessions.map((session) => (
                      <article key={session.id} className="role-play-session-row">
                        <div>
                          <strong>{session.scenarioName}</strong>
                          <span>{formatDate(session.createdAt)} · {session.interactionFormat} · {session.report.objectiveOutcome}</span>
                        </div>
                        <button className="role-play-secondary-btn" type="button" onClick={() => openSavedReport(session)}>
                          Review report <ArrowRight size={15} />
                        </button>
                      </article>
                    ))}
                  </div>
                ) : (
                  <p className="role-play-no-sessions">Completed role-plays and their reports will appear here.</p>
                )}
              </section>
            </div>
          ) : step === 'describe' ? (
            <section className="role-play-setup-card role-play-setup-card-describe">
              <div className="role-play-step-heading">
                <span className="role-play-step-icon"><CircleHelp size={21} /></span>
                <div>
                  <span className="eyebrow">STEP 1 · SCENARIO SETUP</span>
                  <h2>What conversation would you like to practice?</h2>
                  <p>Describe the situation in your own words. Commio will ask only for context it needs to shape a realistic scenario.</p>
                </div>
              </div>
              <div className="role-play-chat-history" ref={setupConversationRef} aria-live="polite">
                {setupConversation.map((turn, index) => (
                  <div className={`role-play-chat-bubble ${turn.role}`} key={`${index}-${turn.role}`}>
                    <span>{turn.role === 'user' ? 'You' : 'Commio'}</span>
                    <p>{turn.content}</p>
                  </div>
                ))}
                {!setupConversation.length && (
                  <div className="role-play-example-prompts">
                    <span>QUICK START</span>
                    <strong>Choose a situation</strong>
                    <p>Pick an example to get started. You can edit it before continuing.</p>
                    {[
                      'I need to discuss my workload with my manager.',
                      'I want to practice handling an upset customer.',
                      'I need to disagree with a colleague without creating conflict.',
                    ].map((example) => (
                      <button
                        key={example}
                        type="button"
                        onClick={() => {
                          setSetupInput(example);
                          setupInputRef.current?.focus();
                        }}
                      >
                        {example}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <form
                className="role-play-composer"
                onSubmit={(event) => {
                  event.preventDefault();
                  void submitSetup();
                }}
              >
                <label className="role-play-composer-label" htmlFor="role-play-setup-input">
                  <strong>Your situation</strong>
                  <span>Who is involved, and what would you like to achieve?</span>
                </label>
                <textarea
                  ref={setupInputRef}
                  id="role-play-setup-input"
                  value={setupInput}
                  onChange={(event) => setSetupInput(event.target.value)}
                  placeholder="For example: I need to discuss my workload with my manager..."
                  rows={3}
                  maxLength={8000}
                  disabled={loading}
                  aria-describedby="role-play-setup-hint role-play-setup-count"
                />
                <p className="role-play-composer-hint" id="role-play-setup-hint">
                  A sentence or two is enough. You can refine the scenario in the next step.
                </p>
                <div className="role-play-composer-footer">
                  <span id="role-play-setup-count">{setupInput.length.toLocaleString()} / 8,000 characters</span>
                  <button type="submit" className="role-play-primary-btn" disabled={loading || !setupInput.trim()}>
                    {loading ? <LoaderCircle className="role-play-spin" size={16} /> : <Sparkles size={16} />}
                    {loading ? 'Building scenario…' : setupConversation.length ? 'Continue setup' : 'Build my scenario'}
                  </button>
                </div>
              </form>
              <p className="role-play-privacy-note">
                <ShieldCheck size={15} aria-hidden="true" />
                <span>Your description is sent to Commio AI. Saved scenarios and reports stay in this browser on this device.</span>
              </p>
            </section>
          ) : step === 'review' && scenario ? (
            <section className="role-play-setup-card">
              <div className="role-play-step-heading">
                <span className="role-play-step-icon"><Check size={21} /></span>
                <div>
                  <span className="eyebrow">STEP 2 · REVIEW SCENARIO</span>
                  <h2>Review and adjust your scenario</h2>
                  <p>Update any detail before you prepare or start. Each attempt gets its own report.</p>
                </div>
              </div>
              <div className="role-play-scenario-form">
                <label className="role-play-field role-play-field-wide">
                  Scenario name
                  <input value={scenarioNameInput} onChange={(event) => setScenarioNameInput(event.target.value)} maxLength={120} />
                </label>
                <label className="role-play-field role-play-field-wide">
                  Situation
                  <textarea value={scenario.situationDescription} onChange={(event) => updateScenario('situationDescription', event.target.value)} rows={3} />
                </label>
                <label className="role-play-field">
                  Practice objective
                  <input value={scenario.practiceObjective} onChange={(event) => updateScenario('practiceObjective', event.target.value)} />
                </label>
                <label className="role-play-field">
                  Simulated person
                  <input value={scenario.simulatedPersonRole} onChange={(event) => updateScenario('simulatedPersonRole', event.target.value)} />
                </label>
                <label className="role-play-field">
                  Relationship
                  <input value={scenario.relationship} onChange={(event) => updateScenario('relationship', event.target.value)} />
                </label>
                <label className="role-play-field">
                  Initial attitude
                  <select value={scenario.initialAttitude} onChange={(event) => updateScenario('initialAttitude', event.target.value)}>
                    {['Supportive', 'Neutral', 'Skeptical', 'Resistant', 'Frustrated', 'Defensive', 'Unpredictable'].map((item) => <option key={item}>{item}</option>)}
                  </select>
                </label>
                <label className="role-play-field">
                  Difficulty
                  <select value={scenario.difficulty} onChange={(event) => updateScenario('difficulty', event.target.value as RolePlayScenario['difficulty'])}>
                    {['Easy', 'Realistic', 'Challenging', 'Adaptive'].map((item) => <option key={item}>{item}</option>)}
                  </select>
                </label>
                <label className="role-play-field">
                  Language
                  <select value={scenario.language} onChange={(event) => updateScenario('language', event.target.value)}>
                    {['English', 'Egyptian Arabic', 'Modern Standard Arabic', 'Arabic-English mixed'].map((item) => <option key={item}>{item}</option>)}
                    {!['English', 'Egyptian Arabic', 'Modern Standard Arabic', 'Arabic-English mixed'].includes(scenario.language) && <option>{scenario.language}</option>}
                  </select>
                </label>
                <label className="role-play-field role-play-field-wide">
                  Background and relevant context
                  <textarea value={scenario.background} onChange={(event) => updateScenario('background', event.target.value)} rows={2} />
                </label>
                <label className="role-play-field role-play-field-wide">
                  Desired outcome
                  <textarea value={scenario.desiredOutcome} onChange={(event) => updateScenario('desiredOutcome', event.target.value)} rows={2} />
                </label>
              </div>
              <label className="role-play-save-toggle">
                <input type="checkbox" checked={saveScenario} onChange={(event) => setSaveScenario(event.target.checked)} />
                <span><Save size={16} /> Save this scenario to My Scenarios for next time</span>
              </label>
              <div className="role-play-format-picker">
                <div>
                  <strong>Choose interaction format</strong>
                  <span>Video is selected by default. You can change this before you begin.</span>
                </div>
                <button type="button" className={format === 'video' ? 'selected' : ''} onClick={() => setFormat('video')}>
                  <Video size={17} /> Video <small>Camera + microphone</small>
                </button>
                <button type="button" className={format === 'audio' ? 'selected' : ''} onClick={() => setFormat('audio')}>
                  <Headphones size={17} /> Audio <small>Microphone only</small>
                </button>
              </div>
              <div className="role-play-actions">
                <button type="button" className="role-play-secondary-btn" onClick={() => { setStep('describe'); setScenario(null); }}>
                  <ArrowLeft size={16} /> Back to setup
                </button>
                <button
                  type="button"
                  className="role-play-secondary-btn"
                  disabled={loading || !saveScenario}
                  onClick={() => {
                    setLoading(true);
                    setError('');
                    void persistScenario()
                      .then(() => toast.success('Scenario saved to My Scenarios.'))
                      .catch((reason: unknown) => showError(reason, 'Could not save the scenario.'))
                      .finally(() => setLoading(false));
                  }}
                >
                  <Save size={16} /> Save scenario
                </button>
                <button type="button" className="role-play-secondary-btn" disabled={loading} onClick={() => void requestGuidance()}>
                  {loading ? <LoaderCircle className="role-play-spin" size={16} /> : <Lightbulb size={16} />}
                  Get preparation guidance
                </button>
                <button type="button" className="role-play-primary-btn" disabled={loading} onClick={() => void startSession()}>
                  {loading ? <LoaderCircle className="role-play-spin" size={16} /> : <ArrowRight size={16} />}
                  Start role-play
                </button>
              </div>
            </section>
          ) : step === 'guidance' && scenario && guidance ? (
            <section className="role-play-guidance-card">
              <div className="role-play-step-heading">
                <span className="role-play-step-icon"><Lightbulb size={21} /></span>
                <div>
                  <span className="eyebrow">PRE-SESSION GUIDANCE</span>
                  <h2>Go in with a plan</h2>
                  <p>Review this before you begin. You will not receive coaching while the role-play is in progress.</p>
                </div>
              </div>
              <div className="role-play-guidance-grid">
                {[
                  ['Recommended strategy', guidance.recommendedStrategy],
                  ['A possible opening', guidance.openingStatement],
                  ['Points to communicate', guidance.pointsToCommunicate],
                  ['Possible objections', guidance.possibleObjections],
                  ['Handling difficult responses', guidance.handlingDifficultResponses],
                  ['Mistakes to avoid', guidance.mistakesToAvoid],
                  ['Practical tips', guidance.practicalTips],
                ].map(([title, text]) => (
                  <article key={title}><h3>{title}</h3><p>{text}</p></article>
                ))}
              </div>
              <div className="role-play-actions">
                <button className="role-play-secondary-btn" type="button" onClick={() => setStep('review')}><ArrowLeft size={16} /> Edit scenario</button>
                <button className="role-play-primary-btn" type="button" disabled={loading} onClick={() => void startSession()}>
                  {loading ? <LoaderCircle className="role-play-spin" size={16} /> : <ArrowRight size={16} />}
                  Start role-play
                </button>
              </div>
            </section>
          ) : step === 'session' && scenario ? (
            <section className={`role-play-live ${format}`}>
              <div className="role-play-live-heading">
                <div>
                  <span className="eyebrow">ROLE-PLAY IN PROGRESS · {format.toUpperCase()}</span>
                  <h2>{scenarioNameInput || scenarioName(scenario)}</h2>
                  <p>Stay in the conversation. Commio will not provide hints or coaching until you finish.</p>
                </div>
                <button className="role-play-end-btn" type="button" onClick={() => void finishSession()} disabled={loading}>
                  {loading ? <LoaderCircle className="role-play-spin" size={16} /> : <X size={16} />}
                  {loading ? 'Preparing report…' : 'End role-play'}
                </button>
              </div>
              <div className="role-play-live-grid">
                {format === 'video' ? (
                  <div className="role-play-camera-panel">
                    <video ref={videoRef} autoPlay muted playsInline />
                    <canvas className="role-play-analysis-canvas" ref={canvasRef} aria-hidden="true" />
                    {(!mediaStream || !cameraEnabled) && <div className="role-play-camera-placeholder"><Camera size={26} /><span>{cameraEnabled ? 'Camera preview' : 'Camera is off'}</span></div>}
                    <div className="role-play-media-controls">
                      <button type="button" onClick={toggleMicrophone} aria-label={microphoneMuted ? 'Unmute microphone' : 'Mute microphone'}>
                        {microphoneMuted ? <MicOff size={16} /> : <Mic size={16} />}
                        {microphoneMuted ? 'Unmute' : 'Mute'}
                      </button>
                      <button type="button" onClick={toggleCamera} aria-label={cameraEnabled ? 'Turn camera off' : 'Turn camera on'}>
                        <Camera size={16} /> {cameraEnabled ? 'Camera off' : 'Camera on'}
                      </button>
                    </div>
                    <span className="role-play-media-status"><span /> {microphoneMuted ? 'Microphone muted' : 'Microphone active'}</span>
                  </div>
                ) : (
                  <div className="role-play-audio-panel">
                    <span className="role-play-audio-pulse"><Mic size={27} /></span>
                    <h3>Audio role-play</h3>
                    <p>Your microphone is enabled. Speak naturally or type your response.</p>
                    <span className="role-play-media-status"><span /> Microphone {microphoneMuted ? 'muted' : microphoneReady ? 'active' : 'connecting'}</span>
                    <button
                      type="button"
                      className="role-play-mic-btn role-play-audio-mute"
                      onClick={toggleMicrophone}
                      aria-label={microphoneMuted ? 'Unmute microphone' : 'Mute microphone'}
                    >
                      {microphoneMuted ? <MicOff size={16} /> : <Mic size={16} />}
                      {microphoneMuted ? 'Unmute microphone' : 'Mute microphone'}
                    </button>
                  </div>
                )}
                <div className="role-play-conversation-panel">
                  <div className="role-play-conversation" ref={conversationRef} aria-live="polite">
                    {transcript.map((turn, index) => (
                      <article className={`role-play-turn ${turn.role}`} key={`${index}-${turn.role}`}>
                        <span>{turn.role === 'user' ? 'You' : scenario.simulatedPersonRole}</span>
                        <p>{turn.content}</p>
                      </article>
                    ))}
                    {loading && <div className="role-play-thinking"><LoaderCircle className="role-play-spin" size={16} /> The simulated person is responding…</div>}
                  </div>
                  <form className="role-play-live-composer" onSubmit={(event) => { event.preventDefault(); void sendAnswer(); }}>
                    <textarea
                      value={answer}
                      onChange={(event) => setAnswer(event.target.value)}
                      placeholder="Speak or type your response…"
                      rows={2}
                      maxLength={20000}
                      disabled={loading}
                      aria-label="Your role-play response"
                    />
                    <div>
                      <button type="button" className="role-play-mic-btn" onClick={() => isListening ? recognitionRef.current?.stop() : startVoiceInput()} aria-label={isListening ? 'Stop voice input' : 'Start voice input'}>
                        {isListening ? <MicOff size={17} /> : <Mic size={17} />}
                        {isListening ? 'Listening…' : 'Speak'}
                      </button>
                      <button type="submit" className="role-play-primary-btn" disabled={loading || !answer.trim()}>
                        Respond <ArrowRight size={15} />
                      </button>
                    </div>
                  </form>
                </div>
              </div>
              <p className="role-play-session-privacy">Camera frames are analyzed locally and never uploaded or saved; only summary camera estimates and the conversation transcript are sent to Commio for the report. Browser speech recognition may process audio according to your browser provider's privacy settings.</p>
            </section>
          ) : step === 'report' && report && savedSession ? (
            <section className="role-play-report-card">
              <div className="role-play-report-header">
                <div>
                  <span className="eyebrow">ROLE-PLAY REPORT · {savedSession.interactionFormat.toUpperCase()}</span>
                  <h2>{savedSession.scenarioName}</h2>
                  <p>{formatDate(savedSession.createdAt)} · Objective: {savedSession.scenario.practiceObjective}</p>
                </div>
                <div className={`role-play-outcome ${report.objectiveOutcome === 'Achieved' ? 'achieved' : ''}`}>
                  <span>Objective outcome</span><strong>{report.objectiveOutcome}</strong>
                </div>
              </div>
              <p className="role-play-report-overview">{report.overview}</p>
              <div className="role-play-report-reason"><strong>Why this outcome</strong><p>{report.outcomeReason}</p></div>
              <div className="role-play-report-columns">
                <section><h3>Top strengths</h3><ul>{report.strengths.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul></section>
                <section><h3>Areas to improve</h3><ul>{report.improvements.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul></section>
              </div>
              {report.evidence.length > 0 && (
                <section className="role-play-evidence-section">
                  <h3>Conversation evidence</h3>
                  {report.evidence.map((item, index) => (
                    <blockquote key={`${index}-${item.quote}`}><p>“{item.quote}”</p><cite>{item.observation}</cite></blockquote>
                  ))}
                </section>
              )}
              {savedSession.interactionFormat === 'video' && report.visualObservations.length > 0 && (
                <section className="role-play-evidence-section">
                  <h3>Camera-based observations</h3>
                  {report.visualObservations.map((item, index) => <p className="role-play-visual-observation" key={`${index}-${item}`}>{item}</p>)}
                  <p className="role-play-visual-caveat">Camera indicators use browser-side image heuristics and are estimates, not validated measurements of intent, emotion, or performance.</p>
                </section>
              )}
              {report.alternativeResponses.length > 0 && (
                <section className="role-play-evidence-section">
                  <h3>Suggested alternative responses</h3>
                  {report.alternativeResponses.map((item, index) => (
                    <article className="role-play-alternative" key={`${index}-${item.original}`}>
                      <p><strong>Your response:</strong> {item.original}</p>
                      <p><strong>Alternative:</strong> {item.alternative}</p>
                      <p>{item.whyItMayWork}</p>
                    </article>
                  ))}
                </section>
              )}
              <section className="role-play-evidence-section">
                <h3>Personalized recommendations</h3>
                <ul>{report.recommendations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>
              </section>
              <div className="role-play-report-limitation">
                Report based on the conversation transcript. No numerical scores or unsupported visual findings are generated; camera estimates appear only when enough usable evidence is available.
              </div>
              <div className="role-play-actions role-play-report-actions">
                <button type="button" className="role-play-secondary-btn" onClick={() => downloadReport(savedSession, false)}><Download size={16} /> Export summary</button>
                <button type="button" className="role-play-secondary-btn" onClick={() => downloadReport(savedSession, true)}><Download size={16} /> Export detailed report</button>
                <button type="button" className="role-play-secondary-btn" onClick={() => setPageView('library')}><BookOpen size={16} /> My scenarios &amp; reports</button>
                <button
                  type="button"
                  className="role-play-secondary-btn"
                  onClick={() => navigate(`/exercises?focus=${encodeURIComponent(report.improvements[0] || 'communication')}`)}
                >
                  <BookOpen size={16} /> View recommended exercises
                </button>
                <button type="button" className="role-play-primary-btn" onClick={() => void startSession()}><ArrowRight size={16} /> Retry role-play</button>
              </div>
              <details className="role-play-transcript-details">
                <summary>View conversation transcript</summary>
                {transcript.map((turn, index) => <p key={`${index}-${turn.role}`}><strong>{turn.role === 'user' ? 'You' : scenario?.simulatedPersonRole}:</strong> {turn.content}</p>)}
              </details>
            </section>
          ) : null}
        </div>
      </main>
    </div>
  );
}

export default FreeRolePlay;
