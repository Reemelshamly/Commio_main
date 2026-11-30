import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  FileText,
  Film,
  FolderOpen,
  LoaderCircle,
  UserRound,
} from "lucide-react";
import { Link } from "react-router-dom";
import { BackgroundWaves } from "../components/BackgroundWaves";
import { Sidebar } from "../components/Sidebar";
import { PresentationReport } from "../components/presentation/PresentationReport";
import {
  analyzePresentation,
  type PresentationAnalysisReport,
  type PresentationAnalysisType,
} from "../services/presentationAnalysisService";
import "../styles/presentation.css";

const PRESENTATION_TYPES = [
  "General speech",
  "Academic presentation",
  "Business presentation",
  "Educational lesson",
  "Tutorial / Demonstration",
];

function VideoPreview({ file }: { file: File }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [isReady, setIsReady] = useState(false);

  useEffect(() => {
    const url = URL.createObjectURL(file);
    setVideoUrl(url);
    setIsReady(false);

    return () => {
      URL.revokeObjectURL(url);
    };
  }, [file]);

  return (
    <div className="presentation-video-preview-shell">
      {!isReady && videoUrl && (
        <div className="presentation-video-loading" role="status">
          Preparing video preview…
        </div>
      )}
      {videoUrl && (
        <video
          ref={videoRef}
          key={`${file.name}-${file.size}-${file.lastModified}`}
          src={videoUrl}
          controls
          playsInline
          preload="auto"
          className="presentation-video-preview"
          aria-label="Presentation video preview"
          onLoadedData={() => setIsReady(true)}
          onCanPlay={() => setIsReady(true)}
        />
      )}
    </div>
  );
}

function PdfPreview({ file }: { file: File }) {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const linkRef = useRef<HTMLAnchorElement>(null);
  const [isReady, setIsReady] = useState(false);

  useEffect(() => {
    const url = URL.createObjectURL(file);
    setIsReady(false);
    const frame = frameRef.current;
    const link = linkRef.current;
    if (frame) frame.src = url;
    if (link) link.href = url;
    return () => {
      URL.revokeObjectURL(url);
      frame?.removeAttribute("src");
      link?.removeAttribute("href");
    };
  }, [file]);

  return (
    <div className="presentation-pdf-preview-shell">
      {!isReady && <div className="presentation-pdf-loading" role="status">Preparing PDF preview…</div>}
      <div className="presentation-pdf-preview-toolbar">
        <span>Slides preview</span>
        <a ref={linkRef} target="_blank" rel="noreferrer">
          Open PDF
        </a>
      </div>
      <iframe
        ref={frameRef}
        title="Slides PDF preview"
        className="presentation-pdf-preview"
        onLoad={() => setIsReady(true)}
      />
    </div>
  );
}

export const PresentationPage: React.FC = () => {
  const formRef = useRef<HTMLFormElement>(null);
  const [analysisType, setAnalysisType] = useState({
    bodyLanguage: true,
    contentSlides: true,
  });
  const [videoFile, setVideoFile] = useState<File | null>(null);
  const [slidesFile, setSlidesFile] = useState<File | null>(null);
  const [presentationType, setPresentationType] = useState("General speech");
  const [topic, setTopic] = useState("");
  const [targetAudience, setTargetAudience] = useState("");
  const [isDryRun, setIsDryRun] = useState(false);
  const [isVideoDragActive, setIsVideoDragActive] = useState(false);
  const [isSlidesDragActive, setIsSlidesDragActive] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [report, setReport] = useState<PresentationAnalysisReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState(false);

  const clearReport = () => {
    setReport(null);
    setError(null);
  };

  const clearFilesAndContext = () => {
    formRef.current?.reset();
    setAnalysisType({ bodyLanguage: true, contentSlides: true });
    setVideoFile(null);
    setSlidesFile(null);
    setPresentationType("General speech");
    setTopic("");
    setTargetAudience("");
    setIsDryRun(false);
    setIsVideoDragActive(false);
    setIsSlidesDragActive(false);
    setFileError(null);
    clearReport();
  };

  const setValidatedVideo = (file: File | null) => {
    if (!file) {
      setVideoFile(null);
      setFileError(null);
      return;
    }
    const supported = /\.(mp4|mov|avi|mkv)$/i.test(file.name);
    if (!supported) {
      setFileError("Choose an MP4, MOV, AVI, or MKV presentation video.");
      return;
    }
    if (file.size > 500 * 1024 * 1024) {
      setFileError("The presentation video must be 500 MB or smaller.");
      return;
    }
    setVideoFile(file);
    setFileError(null);
    clearReport();
  };

  const setValidatedSlides = (file: File | null) => {
    if (!file) {
      setSlidesFile(null);
      setFileError(null);
      return;
    }
    if (!/\.pdf$/i.test(file.name)) {
      setFileError("Choose a PDF file for the slides.");
      return;
    }
    if (file.size > 200 * 1024 * 1024) {
      setFileError("The slides PDF must be 200 MB or smaller.");
      return;
    }
    setSlidesFile(file);
    setFileError(null);
    clearReport();
  };

  const selectedAnalysisType: PresentationAnalysisType | null =
    analysisType.bodyLanguage && analysisType.contentSlides
      ? "both"
      : analysisType.bodyLanguage
        ? "body_language"
        : analysisType.contentSlides
          ? "content_slides"
          : null;

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedAnalysisType) return;
    if (!videoFile) {
      setError("Upload a presentation video to continue.");
      return;
    }
    if (
      (selectedAnalysisType === "content_slides" || selectedAnalysisType === "both")
      && !slidesFile
    ) {
      setError("Upload a slides PDF to analyze Content & Slides.");
      return;
    }

    setError(null);
    setReport(null);
    setIsAnalyzing(true);
    try {
      const result = await analyzePresentation({
        analysisType: selectedAnalysisType,
        videoFile,
        slidesPdfFile: slidesFile ?? undefined,
        presentationType,
        topic,
        audience: targetAudience,
        isDryRun,
      });
      setReport(result);
    } catch (analysisError) {
      setError(
        analysisError instanceof Error
          ? analysisError.message
          : "Presentation analysis could not be completed."
      );
    } finally {
      setIsAnalyzing(false);
    }
  };

  const handleAnalyzeAnother = () => {
    clearFilesAndContext();
  };

  return (
    <div className="app presentation-page-shell">
      <BackgroundWaves />
      <Sidebar />

      <main className="main presentation-main">
        <div className="content presentation-page">
          <nav className="presentation-top-nav" aria-label="Presentation setup navigation">
            <div className="presentation-brand">COMMIO · PRESENTATION COACH</div>
            <div className="presentation-nav-links">
              <Link to="/dashboard">Dashboard</Link>
              <Link to="/personal-interview">Interviews</Link>
              <span aria-current="page">Presentation Setup</span>
              <span className="presentation-avatar" aria-label="User profile">
                <UserRound size={16} />
              </span>
            </div>
          </nav>

          <header className="presentation-hero">
            <h1>Presentation Setup</h1>
            <p className="presentation-tagline">
              Provide the video and set optional criteria to start behavioral and content analysis.
            </p>
          </header>
          {report ? (
                <PresentationReport
                  report={report}
                  videoFile={videoFile}
                  slidesPdfFile={slidesFile}
                  presentationType={presentationType}
                  topic={topic}
                  onAnalyzeAnother={handleAnalyzeAnother}
                  onEditContext={() => setReport(null)}
                />
          ) : (
            <form
              ref={formRef}
              className="presentation-input-panel"
              onSubmit={handleSubmit}
              aria-busy={isAnalyzing}
            >
              <div className="presentation-layout-grid">
                <section className="presentation-details-panel" aria-labelledby="focus-context-heading">
                  <div className="presentation-panel-header">
                    <h2 id="focus-context-heading">1. Focus &amp; Context</h2>
                    <span>Card Panel</span>
                  </div>

                  <fieldset className="presentation-focus-group">
                    <legend>Focus Criteria</legend>
                    <div className="presentation-focus-grid">
                      <label className={`presentation-focus-card${analysisType.bodyLanguage ? " is-selected" : ""}`}>
                        <input
                          type="checkbox"
                          checked={analysisType.bodyLanguage}
                          onChange={(event) => {
                            setAnalysisType((current) => {
                              if (!event.target.checked && !current.contentSlides) return current;
                              return { ...current, bodyLanguage: event.target.checked };
                            });
                            clearReport();
                          }}
                        />
                        <span className="presentation-focus-copy">
                          <strong>Body Language</strong>
                          <small>Posture, gesture, gaze</small>
                        </span>
                        {analysisType.bodyLanguage && <CheckCircle2 size={17} />}
                      </label>
                      <label className={`presentation-focus-card${analysisType.contentSlides ? " is-selected" : ""}`}>
                        <input
                          type="checkbox"
                          checked={analysisType.contentSlides}
                          onChange={(event) => {
                            setAnalysisType((current) => {
                              if (!event.target.checked && !current.bodyLanguage) return current;
                              return { ...current, contentSlides: event.target.checked };
                            });
                            if (!event.target.checked) setSlidesFile(null);
                            clearReport();
                          }}
                        />
                        <span className="presentation-focus-copy">
                          <strong>Content &amp; Slides</strong>
                          <small>Coverage, flow, text</small>
                        </span>
                        {analysisType.contentSlides && <CheckCircle2 size={17} />}
                      </label>
                    </div>
                  </fieldset>

                  <div className="presentation-context-fields">
                    <h3>Context &amp; Details</h3>
                    <label className="presentation-form-field">
                      <span>Presentation Type</span>
                      <select
                        value={presentationType}
                        onChange={(event) => setPresentationType(event.target.value)}
                      >
                        {PRESENTATION_TYPES.map((type) => (
                          <option key={type} value={type}>{type}</option>
                        ))}
                      </select>
                    </label>
                    <label className="presentation-form-field">
                      <span>Topic</span>
                      <input
                        value={topic}
                        onChange={(event) => setTopic(event.target.value)}
                        placeholder="e.g. Causes of air pollution"
                      />
                    </label>
                    <label className="presentation-form-field">
                      <span>Target Audience</span>
                      <input
                        value={targetAudience}
                        onChange={(event) => setTargetAudience(event.target.value)}
                        placeholder="e.g. University students"
                      />
                    </label>
                  </div>
                </section>

                <section className="presentation-media-panel" aria-labelledby="media-heading">
                  <div className="presentation-panel-header">
                    <h2 id="media-heading">2. Presentation Video &amp; Slides</h2>
                    <span>Card Panel</span>
                  </div>

                  <div
                    className={`presentation-media-drop presentation-video-drop${videoFile ? " has-file" : ""}${isVideoDragActive ? " is-drag-active" : ""}`}
                    onDragEnter={(event) => {
                      event.preventDefault();
                      setIsVideoDragActive(true);
                    }}
                    onDragOver={(event) => event.preventDefault()}
                    onDragLeave={(event) => {
                      if (!event.currentTarget.contains(event.relatedTarget as Node)) setIsVideoDragActive(false);
                    }}
                    onDrop={(event) => {
                      event.preventDefault();
                      setIsVideoDragActive(false);
                      setValidatedVideo(event.dataTransfer.files?.[0] ?? null);
                    }}
                  >
                    <input
                      id="presentation-video"
                      className="presentation-file-input"
                      type="file"
                      accept=".mp4,.mov,.avi,.mkv,video/mp4,video/quicktime,video/x-msvideo"
                      onChange={(event) => setValidatedVideo(event.target.files?.[0] ?? null)}
                    />
                    {videoFile ? (
                      <div className="presentation-selected-media">
                        <Film size={34} />
                        <div>
                          <strong>{videoFile.name}</strong>
                          <small>{(videoFile.size / (1024 * 1024)).toFixed(1)} MB</small>
                        </div>
                        <label className="presentation-media-button" htmlFor="presentation-video">Replace</label>
                        <button type="button" onClick={() => setValidatedVideo(null)} aria-label="Remove video">Remove</button>
                      </div>
                    ) : (
                      <>
                        <Film size={38} />
                        <strong>Drag &amp; drop your presentation video</strong>
                        <span>Supported formats: MP4, MOV, AVI, MKV (up to 500 MB)</span>
                        <label className="presentation-media-button" htmlFor="presentation-video">Choose Video</label>
                      </>
                    )}
                  </div>

                  {videoFile && <VideoPreview file={videoFile} />}

                  {analysisType.contentSlides && (
                  <div
                    className={`presentation-media-drop presentation-slides-drop${slidesFile ? " has-file" : ""}${isSlidesDragActive ? " is-drag-active" : ""}`}
                    onDragEnter={(event) => {
                      event.preventDefault();
                      setIsSlidesDragActive(true);
                    }}
                    onDragOver={(event) => event.preventDefault()}
                    onDragLeave={(event) => {
                      if (!event.currentTarget.contains(event.relatedTarget as Node)) setIsSlidesDragActive(false);
                    }}
                    onDrop={(event) => {
                      event.preventDefault();
                      setIsSlidesDragActive(false);
                      setValidatedSlides(event.dataTransfer.files?.[0] ?? null);
                    }}
                  >
                    <input
                      id="presentation-slides"
                      className="presentation-file-input"
                      type="file"
                      accept=".pdf,application/pdf"
                      onChange={(event) => setValidatedSlides(event.target.files?.[0] ?? null)}
                    />
                    {slidesFile ? (
                      <div className="presentation-selected-media">
                        <FileText size={28} />
                        <div>
                          <strong>{slidesFile.name}</strong>
                          <small>{(slidesFile.size / (1024 * 1024)).toFixed(1)} MB</small>
                        </div>
                        <label className="presentation-media-button" htmlFor="presentation-slides">Replace</label>
                        <button type="button" onClick={() => setValidatedSlides(null)} aria-label="Remove PDF">Remove</button>
                      </div>
                    ) : (
                      <>
                        <FolderOpen size={28} />
                        <strong>Slides PDF (Optional)</strong>
                        <span>Drag &amp; drop your slides (PDF, up to 200 MB)</span>
                        <label className="presentation-media-button" htmlFor="presentation-slides">Choose PDF</label>
                      </>
                    )}
                  </div>
                  )}

                  {slidesFile && <PdfPreview file={slidesFile} />}

                  <label className="presentation-dry-run">
                    <span>
                      <strong>Dry Run / Practice Mode</strong>
                      <small id="presentation-dry-run-help">Run a practice analysis without saving a report.</small>
                    </span>
                    <input
                      type="checkbox"
                      checked={isDryRun}
                      aria-describedby="presentation-dry-run-help"
                      onChange={(event) => setIsDryRun(event.target.checked)}
                    />
                    <span className="presentation-toggle" aria-hidden="true" />
                  </label>
                </section>
              </div>

              {fileError && (
                <div className="presentation-error-alert" role="alert">
                  <AlertCircle size={18} />
                  <span>{fileError}</span>
                </div>
              )}

              {error && (
                <div className="presentation-error-alert" role="alert">
                  <AlertCircle size={18} />
                  <span>{error}</span>
                </div>
              )}

              <div className="presentation-submit-row">
                <p>
                  {selectedAnalysisType === "both"
                    ? "Body Language and Content & Slides analysis are selected."
                    : selectedAnalysisType === "body_language"
                      ? "Body Language analysis is selected."
                      : selectedAnalysisType === "content_slides"
                        ? "Content & Slides analysis is selected."
                        : "Select at least one analysis type."}
                </p>
                <button
                  className="presentation-submit-button"
                  type="submit"
                  disabled={
                    !videoFile ||
                    !selectedAnalysisType ||
                    ((selectedAnalysisType === "content_slides" || selectedAnalysisType === "both") && !slidesFile) ||
                    isAnalyzing
                  }
                >
                  {isAnalyzing ? (
                    <>
                      <LoaderCircle className="presentation-spinner" size={18} />
                      Analyzing presentation…
                    </>
                  ) : (
                    <>
                      Start Analysis
                      <ArrowRight size={18} />
                    </>
                  )}
                </button>
              </div>
            </form>
          )}
        </div>
      </main>
    </div>
  );
};