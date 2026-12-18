'use client';

import { useEffect, useRef, useState } from 'react';
import {
  Camera,
  CameraOff,
  Mic,
  MicOff,
  AlertCircle,
  RefreshCw,
  Settings,
  LockKeyhole,
} from 'lucide-react';
import { LiveFrameAnalyzer } from '@/lib/video-analysis';
import type { VideoFrameMetrics } from '@/lib/video-analysis';

export type VideoMetrics = VideoFrameMetrics;
export type MicrophoneStatus = 'ready' | 'muted' | 'unavailable' | 'paused';

const FRAME_W = 160;
const FRAME_H = 90;

interface LiveCameraFeedProps {
  className?: string;
  isSessionPaused?: boolean;
  onStreamReady?: (stream: MediaStream) => void;
  onStreamError?: (error: string) => void;
  onVideoMetrics?: (metrics: VideoMetrics) => void;
  onCameraStateChange?: (active: boolean) => void;
  onMicrophoneStatusChange?: (status: MicrophoneStatus) => void;
}

export default function LiveCameraFeed({
  className = '',
  isSessionPaused = false,
  onStreamReady,
  onStreamError,
  onVideoMetrics,
  onCameraStateChange,
  onMicrophoneStatusChange,
}: LiveCameraFeedProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const analyzerRef = useRef<LiveFrameAnalyzer | null>(null);
  const metricsHandlerRef = useRef<((metrics: VideoMetrics) => void) | null>(null);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [isCameraOff, setIsCameraOff] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isTroubleshootingOpen, setIsTroubleshootingOpen] = useState(false);
  const hasAudioTrack = Boolean(stream?.getAudioTracks().length);
  const microphoneStatus: MicrophoneStatus = !hasAudioTrack
    ? 'unavailable'
    : isSessionPaused
      ? 'paused'
      : isMuted
        ? 'muted'
        : 'ready';
  const isCameraActive = Boolean(stream && !isCameraOff && !error && !isLoading);
  const isEyeTrackingActive = Boolean(onVideoMetrics && isCameraActive && !isSessionPaused);

  useEffect(() => {
    stream?.getAudioTracks().forEach((track) => {
      track.enabled = !isMuted && !isSessionPaused;
    });
  }, [stream, isMuted, isSessionPaused]);

  useEffect(() => {
    onMicrophoneStatusChange?.(microphoneStatus);
  }, [microphoneStatus, onMicrophoneStatusChange]);

  useEffect(() => {
    onCameraStateChange?.(isCameraActive);
  }, [isCameraActive, onCameraStateChange]);

  // Start Camera
  const startCamera = async () => {
    setIsLoading(true);
    setError(null);
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error('Camera access is not supported by this browser.');
      }

      let mediaStream: MediaStream;
      try {
        mediaStream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        });
      } catch (err: any) {
        if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
          let cameraPermission: PermissionState | undefined;
          try {
            cameraPermission = (
              await navigator.permissions?.query({ name: 'camera' as PermissionName })
            )?.state;
          } catch {
            // The Permissions API is not supported consistently across browsers.
          }
          if (cameraPermission === 'denied') {
            throw err;
          }

          // A microphone denial should not prevent camera-based video analysis.
          mediaStream = await navigator.mediaDevices.getUserMedia({
            video: { width: { ideal: 1280 }, height: { ideal: 720 } },
            audio: false,
          });
        } else {
          throw err;
        }
      }

      stopStream();
      setStream(mediaStream);
      streamRef.current = mediaStream;
      if (videoRef.current) {
        videoRef.current.srcObject = mediaStream;
        await videoRef.current.play().catch(() => {});
      }
      setIsLoading(false);
      analyzerRef.current?.reset();
      onStreamReady?.(mediaStream);
    } catch (err: any) {
      console.warn('Webcam permission error:', err);
      let errMsg = 'Could not access webcam.';
      if (
        err.name === 'NotAllowedError' ||
        err.name === 'PermissionDeniedError' ||
        err.message?.includes('Permission denied')
      ) {
        errMsg =
          'Camera permission denied. Please allow camera access in your browser settings (click the camera/shield icon in the address bar), then click "Retry Camera" below.';
      } else if (err.name === 'NotFoundError') {
        errMsg = 'No camera found. Please connect a camera and retry.';
      } else if (err.name === 'NotReadableError') {
        errMsg =
          'Camera is in use by another application. Close other apps using the camera and retry.';
      } else if (err.name === 'OverconstrainedError') {
        errMsg =
          'Camera does not support the requested resolution. Retrying with default settings...';
        try {
          const fallbackStream = await navigator.mediaDevices.getUserMedia({
            video: true,
            audio: {
              echoCancellation: true,
              noiseSuppression: true,
              autoGainControl: true,
            },
          });
          setStream(fallbackStream);
          streamRef.current = fallbackStream;
          if (videoRef.current) {
            videoRef.current.srcObject = fallbackStream;
            await videoRef.current.play().catch(() => {});
          }
          setIsLoading(false);
          analyzerRef.current?.reset();
          onStreamReady?.(fallbackStream);
          return;
        } catch {
          errMsg = 'Could not access webcam with any settings.';
        }
      } else if (!window.isSecureContext) {
        errMsg =
          'Camera access requires a secure connection. Open this app on HTTPS or localhost, then retry.';
      }
      setError(errMsg);
      setIsLoading(false);
      onStreamError?.(errMsg);
    }
  };

  // Release the camera on unmount. Reading `stream` from state in the cleanup
  // closure captured null on mount, so the tracks stayed live after the feed
  // went away and a later session could fail to open the camera at all.
  function stopStream() {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }

  useEffect(() => {
    analyzerRef.current = new LiveFrameAnalyzer();
    void startCamera();
    return () => {
      stopStream();
      if (videoRef.current) videoRef.current.srcObject = null;
    };
  }, []);

  // Real-time canvas frame analysis loop for posture & eye contact telemetry
  useEffect(() => {
    if (!onVideoMetrics || isLoading || error || isCameraOff || isSessionPaused) return;

    // Keep the handler in a ref: the parent re-creates its callback on renders,
    // and depending on it here would tear down and restart the loop each time.
    metricsHandlerRef.current = onVideoMetrics;

    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    if (!ctx) return;

    canvas.width = FRAME_W;
    canvas.height = FRAME_H;

    const analyzer = analyzerRef.current ?? new LiveFrameAnalyzer();
    analyzerRef.current = analyzer;

    let stopped = false;
    let inFlight = false;

    const tick = () => {
      if (stopped || inFlight) return;
      const video = videoRef.current;
      if (!video || video.readyState < 2) return;

      inFlight = true;
      try {
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
        const frame = ctx.getImageData(0, 0, canvas.width, canvas.height);
        const metrics = analyzer.update(frame, Date.now());
        metricsHandlerRef.current?.(metrics);
      } catch (e) {
        console.warn('Canvas frame sampling error:', e);
      } finally {
        inFlight = false;
      }
    };

    // requestAnimationFrame keeps sampling in step with the camera's own frame
    // cadence; a fixed interval fires many times per decoded frame and reads as
    // a frozen or stuttering score.
    let rafId = requestAnimationFrame(function loop() {
      if (stopped) return;
      tick();
      rafId = requestAnimationFrame(loop);
    });

    return () => {
      stopped = true;
      cancelAnimationFrame(rafId);
    };
  }, [isLoading, error, isCameraOff, isSessionPaused, onVideoMetrics]);

  // Toggle Video Track
  const toggleCamera = () => {
    if (stream) {
      const videoTrack = stream.getVideoTracks()[0];
      if (videoTrack) {
        videoTrack.enabled = isCameraOff;
        setIsCameraOff(!isCameraOff);
      }
    } else {
      startCamera();
    }
  };

  // Toggle Audio Track
  const toggleMute = () => {
    if (stream) {
      if (!hasAudioTrack) return;
      setIsMuted((muted) => !muted);
    }
  };

  const cameraOff = !stream || isCameraOff || Boolean(error);
  const cameraAccessDenied = Boolean(error?.toLowerCase().includes('permission'));
  const cameraTroubleshootingText = error?.toLowerCase().includes('no camera')
    ? 'No camera was found. Connect a camera, then retry.'
    : error?.toLowerCase().includes('in use')
      ? 'Another app is using the camera. Close it, then retry.'
      : 'Check camera permissions using the camera icon in your browser bar, then retry.';
  const monitoringStatus = isSessionPaused
    ? 'Paused'
    : isCameraActive
      ? 'Active'
      : 'Pending';

  return (
    <div className={`w-full min-w-0 ${className}`}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
            <Camera size={17} />
          </span>
          <div>
            <h2 className="text-sm font-bold text-foreground">Camera Preview</h2>
            <p className="text-[10px] text-muted-foreground">Monitoring: {monitoringStatus}</p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setIsSettingsOpen((open) => !open)}
          aria-expanded={isSettingsOpen}
          aria-controls="live-camera-settings"
          className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[11px] font-semibold text-foreground transition-colors hover:bg-muted sm:text-xs"
        >
          <Settings size={14} />
          Camera &amp; mic settings
        </button>
      </div>

      <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 shadow-sm">
        <div className="live-camera-preview-stage relative aspect-[1.12/1] min-h-[300px] overflow-hidden bg-[#111a2d] text-white">
          <canvas ref={canvasRef} className="hidden" />
          <video
            ref={videoRef}
            autoPlay
            playsInline
            muted
            className={`h-full w-full object-cover transition-opacity duration-300 ${
              isCameraOff || error || isLoading ? 'opacity-0' : 'opacity-100'
            }`}
          />

          <span className="pointer-events-none absolute left-4 top-4 h-7 w-7 border-l border-t border-white/35" aria-hidden="true" />
          <span className="pointer-events-none absolute right-4 top-4 h-7 w-7 border-r border-t border-white/35" aria-hidden="true" />
          <span className="pointer-events-none absolute bottom-4 left-4 h-7 w-7 border-b border-l border-white/35" aria-hidden="true" />
          <span className="pointer-events-none absolute bottom-4 right-4 h-7 w-7 border-b border-r border-white/35" aria-hidden="true" />

          {isLoading && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-[#111a2d] p-4 text-center">
              <RefreshCw size={21} className="animate-spin text-primary" />
              <p className="text-sm font-semibold">Preparing camera preview</p>
              <p className="text-xs text-white/65">Allow camera access to begin your session.</p>
            </div>
          )}

          {error && !isLoading && (
            <div className="absolute inset-0 flex items-center justify-center overflow-y-auto bg-[#111a2d]/95 px-5 py-8 text-center">
              <div className="my-auto flex max-w-sm flex-col items-center">
                <span className="mb-4 grid h-14 w-14 place-items-center rounded-2xl border border-amber-200/20 bg-amber-200/15 text-amber-200 shadow-[0_0_24px_rgba(251,191,36,0.12)]">
                  {cameraAccessDenied ? (
                    <Camera size={25} />
                  ) : (
                    <AlertCircle size={25} />
                  )}
                </span>
                <h3 className="text-sm font-semibold">
                  {cameraAccessDenied
                    ? 'Camera Access Needed'
                    : error.toLowerCase().includes('no camera')
                      ? 'Camera Not Found'
                      : error.toLowerCase().includes('in use')
                        ? 'Camera Is In Use'
                        : 'Camera Preview Unavailable'}
                </h3>
                <p className="mt-1.5 max-w-xs text-[11px] leading-relaxed text-white/70">
                  {cameraAccessDenied
                    ? 'To begin your session, please allow camera access in your browser.'
                    : cameraTroubleshootingText}
                </p>
                {cameraAccessDenied && (
                  <div className="mt-3 rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-[10px] text-white/75">
                    1. Click the camera icon in your browser bar <span className="px-1 text-white/35">·</span>
                    2. Choose “Allow”
                  </div>
                )}
                <button
                  type="button"
                  onClick={startCamera}
                  className="mt-4 inline-flex items-center gap-2 rounded-lg bg-teal-500 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-teal-400"
                >
                  <Camera size={14} />
                  Enable Camera Preview
                </button>
                <button
                  type="button"
                  onClick={() => setIsTroubleshootingOpen((open) => !open)}
                  aria-expanded={isTroubleshootingOpen}
                  className="mt-2 text-[10px] text-white/60 underline underline-offset-2 hover:text-white"
                >
                  Troubleshoot connection
                </button>
                {isTroubleshootingOpen && (
                  <p className="mt-2 max-w-xs text-[10px] leading-relaxed text-white/65">
                    {cameraTroubleshootingText}
                  </p>
                )}
              </div>
            </div>
          )}

          {isCameraOff && !error && !isLoading && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-[#111a2d] text-center text-white/75">
              <CameraOff size={26} />
              <p className="text-sm font-semibold">Camera is off</p>
              <p className="text-[11px]">Turn it back on in camera settings.</p>
            </div>
          )}

          {!isLoading && !error && (
            <div className="absolute inset-x-3 top-3 flex flex-wrap gap-1.5">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-black/65 px-2 py-1 text-[10px] font-medium text-white">
                <span className={`h-1.5 w-1.5 rounded-full ${stream && !isCameraOff ? 'bg-emerald-400' : 'bg-white/50'}`} />
                Camera {stream && !isCameraOff ? 'active' : 'off'}
              </span>
              {onVideoMetrics && (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-black/65 px-2 py-1 text-[10px] font-medium text-white">
                  <span className={`h-1.5 w-1.5 rounded-full ${isEyeTrackingActive ? 'bg-emerald-400' : 'bg-white/50'}`} />
                  Eye tracking {isSessionPaused ? 'paused' : isEyeTrackingActive ? 'active' : 'off'}
                </span>
              )}
              <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-black/65 px-2 py-1 text-[10px] font-medium text-white">
                <span className={`h-1.5 w-1.5 rounded-full ${microphoneStatus === 'ready' ? 'bg-emerald-400' : 'bg-white/50'}`} />
                Mic {microphoneStatus === 'ready' ? 'ready' : microphoneStatus}
              </span>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5 border-t border-white/10 bg-slate-950 px-3 py-2">
          <span className="inline-flex items-center gap-1 rounded-full border border-amber-300/20 bg-amber-300/10 px-2 py-1 text-[9px] font-medium text-amber-200">
            {microphoneStatus === 'ready' ? <Mic size={11} /> : <MicOff size={11} />}
            {microphoneStatus === 'ready'
              ? 'Mic is on'
              : microphoneStatus === 'paused'
                ? 'Mic paused'
                : 'Mic is muted'}
          </span>
          <span className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/5 px-2 py-1 text-[9px] font-medium text-white/65">
            <CameraOff size={11} />
            {cameraOff ? 'Camera off' : 'Camera on'}
          </span>
          <span className="ml-auto inline-flex items-center gap-1 text-[9px] text-white/60">
            <LockKeyhole size={10} />
            Video analyzed securely
          </span>
        </div>
      </div>

      {isSettingsOpen && (
        <div
          id="live-camera-settings"
          className="mt-2 flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card p-3"
        >
          <button
            type="button"
            onClick={toggleMute}
            disabled={!hasAudioTrack}
            aria-pressed={hasAudioTrack && !isMuted}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-semibold text-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
            title={!hasAudioTrack ? 'Microphone is unavailable' : isMuted ? 'Turn microphone on' : 'Mute microphone'}
          >
            {isMuted || !hasAudioTrack ? <MicOff size={14} /> : <Mic size={14} />}
            Microphone {isMuted || !hasAudioTrack ? 'off' : 'on'}
          </button>
          <button
            type="button"
            onClick={toggleCamera}
            disabled={isLoading}
            aria-pressed={Boolean(stream && !isCameraOff)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-semibold text-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
            title={isCameraOff ? 'Turn camera on' : 'Turn camera off'}
          >
            {isCameraOff ? <CameraOff size={14} /> : <Camera size={14} />}
            Camera {isCameraOff ? 'off' : 'on'}
          </button>
          <span className="text-[11px] text-muted-foreground">
            {microphoneStatus === 'ready'
              ? 'Microphone ready'
              : microphoneStatus === 'paused'
                ? 'Microphone paused'
                : microphoneStatus === 'muted'
                  ? 'Microphone muted'
                  : 'Microphone unavailable'}
          </span>
        </div>
      )}
    </div>
  );
}
