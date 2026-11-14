'use client';

import { useEffect, useRef, useState } from 'react';
import { Camera, CameraOff, Mic, MicOff, AlertCircle, RefreshCw } from 'lucide-react';
import { LiveFrameAnalyzer } from '@/lib/video-analysis';
import type { VideoFrameMetrics } from '@/lib/video-analysis';

export type VideoMetrics = VideoFrameMetrics;

const FRAME_W = 160;
const FRAME_H = 90;

interface LiveCameraFeedProps {
  className?: string;
  overlayLabel?: string;
  showTimer?: boolean;
  /** Visually hides the candidate's self-view video while keeping frame
      analysis running (used by Focus Mode). */
  hideSelfView?: boolean;
  onStreamReady?: (stream: MediaStream) => void;
  onStreamError?: (error: string) => void;
  onVideoMetrics?: (metrics: VideoMetrics) => void;
}

export default function LiveCameraFeed({
  className = '',
  overlayLabel = 'LIVE',
  showTimer = true,
  hideSelfView = false,
  onStreamReady,
  onStreamError,
  onVideoMetrics,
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
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  // Timer
  useEffect(() => {
    if (!showTimer) return;
    const interval = setInterval(() => {
      setElapsedSeconds((s) => s + 1);
    }, 1000);
    return () => clearInterval(interval);
  }, [showTimer]);

  const formatTime = (s: number) => {
    const m = Math.floor(s / 60)
      .toString()
      .padStart(2, '0');
    const sec = (s % 60).toString().padStart(2, '0');
    return `${m}:${sec}`;
  };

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
    if (!onVideoMetrics || isLoading || error || isCameraOff) return;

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
  }, [isLoading, error, isCameraOff, onVideoMetrics]);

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
      const audioTrack = stream.getAudioTracks()[0];
      if (audioTrack) {
        audioTrack.enabled = isMuted;
        setIsMuted(!isMuted);
      }
    }
  };

  return (
    <div
      className={`relative bg-slate-950 rounded-xl overflow-hidden shadow-elevated border border-border group ${className}`}
    >
      {/* Hidden processing canvas */}
      <canvas ref={canvasRef} className="hidden" />

      {/* Video Element */}
      <video
        ref={videoRef}
        autoPlay
        playsInline
        muted
        className={`w-full h-full object-cover transition-opacity duration-300 ${
          isCameraOff || error || isLoading || hideSelfView ? 'opacity-0' : 'opacity-100'
        }`}
      />

      {/* Loading Overlay */}
      {isLoading && (
        <div className="absolute inset-0 flex flex-col items-center justify-center bg-slate-900/90 text-white p-6 animate-fade-in">
          <RefreshCw size={32} className="animate-spin text-primary mb-3" />
          <p className="text-sm font-semibold">Requesting camera access…</p>
          <p className="text-xs text-white/60 mt-1">
            Please allow camera permissions in your browser
          </p>
        </div>
      )}

      {/* Error Fallback */}
      {error && !isLoading && (
        <div className="absolute inset-0 flex flex-col items-center justify-center bg-slate-900 text-white p-6 text-center animate-fade-in">
          <div className="w-12 h-12 rounded-full bg-negative/20 border border-negative/40 flex items-center justify-center mb-3">
            <AlertCircle size={24} className="text-negative" />
          </div>
          <p className="text-sm font-semibold text-white mb-1">Camera Offline</p>
          <p className="text-xs text-white/60 max-w-xs mb-4 leading-relaxed">{error}</p>
          <button onClick={startCamera} className="btn-primary text-xs px-4 py-2 hover-pop">
            <RefreshCw size={14} /> Retry Camera
          </button>
        </div>
      )}

      {/* Camera Off Overlay */}
      {isCameraOff && !error && !isLoading && (
        <div className="absolute inset-0 flex flex-col items-center justify-center bg-slate-900 text-white/50 animate-fade-in">
          <div className="w-16 h-16 rounded-full bg-white/10 flex items-center justify-center mb-3">
            <CameraOff size={28} />
          </div>
          <p className="text-sm font-medium">Camera is disabled</p>
        </div>
      )}

      {/* Live Badge & Timer Overlay */}
      {!isLoading && !error && (
        <>
          <div className="absolute top-3 left-3 flex items-center gap-2 px-3 py-1.5 rounded-full bg-negative/90 backdrop-blur-md border border-white/20 shadow-md">
            <span className="w-2 h-2 rounded-full bg-white animate-ping" />
            <span className="text-white text-xs font-bold tracking-wider">{overlayLabel}</span>
          </div>

          {showTimer && (
            <div className="absolute top-3 right-3 px-3.5 py-1.5 rounded-full bg-black/60 backdrop-blur-md border border-white/15 font-mono text-xs font-semibold text-white">
              {formatTime(elapsedSeconds)}
            </div>
          )}
        </>
      )}

      {/* Floating Control Bar */}
      {!isLoading && (
        <div className="absolute bottom-3 left-1/2 -translate-x-1/2 flex items-center gap-2 px-3 py-2 rounded-full bg-black/70 backdrop-blur-md border border-white/15 shadow-lg transition-transform duration-200 group-hover:scale-105">
          <button
            type="button"
            onClick={toggleMute}
            className={`p-2 rounded-full transition-all duration-200 ${
              isMuted ? 'bg-negative text-white' : 'bg-white/15 text-white hover:bg-white/30'
            }`}
            title={isMuted ? 'Unmute microphone' : 'Mute microphone'}
          >
            {isMuted ? <MicOff size={15} /> : <Mic size={15} />}
          </button>
          <button
            type="button"
            onClick={toggleCamera}
            className={`p-2 rounded-full transition-all duration-200 ${
              isCameraOff ? 'bg-negative text-white' : 'bg-white/15 text-white hover:bg-white/30'
            }`}
            title={isCameraOff ? 'Enable camera' : 'Disable camera'}
          >
            {isCameraOff ? <CameraOff size={15} /> : <Camera size={15} />}
          </button>
        </div>
      )}
    </div>
  );
}
