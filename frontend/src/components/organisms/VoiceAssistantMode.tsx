import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowRight, Keyboard, Mic, MicOff, PhoneOff, RotateCcw, Volume2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import i18n, { tx } from '../../i18n';

export type VoicePhase = 'ready' | 'listening' | 'processing' | 'responding' | 'completed' | 'error';

export type VoiceAction = { label: string; path: string };

export type VoiceTurnResult = {
  reply: string;
  actions?: VoiceAction[];
  navigated?: boolean;
};

interface VoiceAssistantModeProps {
  onSendTranscript: (transcript: string) => Promise<VoiceTurnResult>;
  onOpenAction: (path: string) => void;
  onEndVoice: () => void;
}

function getSpeechLang(): string {
  const code = i18n.language.split('-')[0] as 'en' | 'ta' | 'hi';
  return ({ en: 'en-IN', ta: 'ta-IN', hi: 'hi-IN' })[code] || 'en-IN';
}

export function VoiceAssistantMode({
  onSendTranscript,
  onOpenAction,
  onEndVoice,
}: VoiceAssistantModeProps) {
  useTranslation();
  const [phase, setPhase] = useState<VoicePhase>('ready');
  const [muted, setMuted] = useState(false);
  const [transcript, setTranscript] = useState('');
  const [replyText, setReplyText] = useState('');
  const [replyActions, setReplyActions] = useState<VoiceAction[]>([]);
  const [errorDetail, setErrorDetail] = useState('');

  const orbStageRef = useRef<HTMLDivElement>(null);
  const sendTranscriptRef = useRef(onSendTranscript);
  sendTranscriptRef.current = onSendTranscript;
  const mountedRef = useRef(true);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const startingRef = useRef(false);
  const submittedForSessionRef = useRef(false);
  const transcriptRef = useRef('');
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const ttsTimerRef = useRef<number | null>(null);
  const speakingWaveRef = useRef<number | null>(null);

  const ttsSupported = typeof window !== 'undefined' && 'speechSynthesis' in window;

  const setOrbLevel = useCallback((level: number) => {
    const clamped = Math.max(0, Math.min(1, level));
    if (orbStageRef.current) {
      orbStageRef.current.style.setProperty('--voice-level', clamped.toFixed(3));
    }
  }, []);

  const stopAudioMeter = useCallback(() => {
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (speakingWaveRef.current !== null) {
      window.clearInterval(speakingWaveRef.current);
      speakingWaveRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    setOrbLevel(0.08);
  }, [setOrbLevel]);

  const stopSpeechOutput = useCallback(() => {
    if (ttsTimerRef.current !== null) {
      window.clearTimeout(ttsTimerRef.current);
      ttsTimerRef.current = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
  }, []);

  const stopRecognition = useCallback(() => {
    const active = recognitionRef.current;
    recognitionRef.current = null;
    startingRef.current = false;
    if (active) {
      active.onresult = null;
      active.onerror = null;
      active.onend = null;
      try {
        active.stop?.();
      } catch {
        try {
          active.abort?.();
        } catch {
          // Ignore cleanup errors on already-ended recognition instances
        }
      }
    }
  }, []);

  const stopAllVoiceHardware = useCallback(() => {
    stopRecognition();
    stopAudioMeter();
    stopSpeechOutput();
  }, [stopAudioMeter, stopRecognition, stopSpeechOutput]);

  const startSpeakingResponse = useCallback((text: string) => {
    if (!mountedRef.current) return;
    stopAudioMeter();
    stopSpeechOutput();
    setPhase('responding');

    // Subtle organic wave motion while the assistant is speaking
    let tick = 0;
    speakingWaveRef.current = window.setInterval(() => {
      tick += 0.38;
      setOrbLevel(0.28 + Math.abs(Math.sin(tick)) * 0.42);
    }, 90);

    const finishSpeaking = () => {
      if (speakingWaveRef.current !== null) {
        window.clearInterval(speakingWaveRef.current);
        speakingWaveRef.current = null;
      }
      if (ttsTimerRef.current !== null) {
        window.clearTimeout(ttsTimerRef.current);
        ttsTimerRef.current = null;
      }
      setOrbLevel(0.1);
      if (mountedRef.current) {
        setPhase('completed');
      }
    };

    if (ttsSupported && text.trim()) {
      try {
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.lang = getSpeechLang();
        utterance.onend = finishSpeaking;
        utterance.onerror = finishSpeaking;
        window.speechSynthesis.speak(utterance);
        // Safety fallback if headless/browser speechSynthesis never emits onend
        const estimatedMs = Math.min(18000, Math.max(2200, text.length * 65));
        ttsTimerRef.current = window.setTimeout(finishSpeaking, estimatedMs);
        return;
      } catch {
        // Fall through to non-TTS timed completion
      }
    }
    ttsTimerRef.current = window.setTimeout(finishSpeaking, 1400);
  }, [setOrbLevel, stopAudioMeter, stopSpeechOutput, ttsSupported]);

  const processTranscript = useCallback(async (spokenText: string) => {
    const clean = spokenText.trim();
    if (!clean || !mountedRef.current) return;
    stopRecognition();
    stopAudioMeter();
    setPhase('processing');
    setOrbLevel(0.32);
    try {
      const result = await sendTranscriptRef.current(clean);
      if (!mountedRef.current || result.navigated) return;
      setReplyText(result.reply);
      setReplyActions(result.actions || []);
      startSpeakingResponse(result.reply);
    } catch {
      if (!mountedRef.current) return;
      setPhase('error');
      setErrorDetail(tx('Could not reach the Daily Utility Assistant. Please try again or switch to text chat.'));
      setOrbLevel(0.05);
    }
  }, [setOrbLevel, startSpeakingResponse, stopAudioMeter, stopRecognition]);

  const startMicMeter = useCallback(async (): Promise<boolean> => {
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      return true;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mountedRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return false;
      }
      streamRef.current = stream;
      try {
        const AudioCtx = window.AudioContext || (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
        if (AudioCtx) {
          const ctx = new AudioCtx();
          audioCtxRef.current = ctx;
          const source = ctx.createMediaStreamSource(stream);
          const analyser = ctx.createAnalyser();
          analyser.fftSize = 256;
          analyser.smoothingTimeConstant = 0.72;
          source.connect(analyser);
          const samples = new Uint8Array(analyser.frequencyBinCount);
          const updateLevel = () => {
            if (!mountedRef.current || !audioCtxRef.current) return;
            analyser.getByteTimeDomainData(samples);
            let sumSquares = 0;
            for (let i = 0; i < samples.length; i += 1) {
              const centered = (samples[i] - 128) / 128;
              sumSquares += centered * centered;
            }
            const rms = Math.sqrt(sumSquares / samples.length);
            // Map quiet -> subtle (0.12), normal -> moderate (0.45), loud -> strong (0.95)
            const level = Math.min(1, Math.max(0.08, rms * 3.8));
            setOrbLevel(level);
            rafRef.current = window.requestAnimationFrame(updateLevel);
          };
          rafRef.current = window.requestAnimationFrame(updateLevel);
        }
      } catch {
        // Optional AudioContext metering unavailable; keep SpeechRecognition active
        setOrbLevel(0.28);
      }
      return true;
    } catch (cause) {
      const name = cause instanceof Error ? cause.name : '';
      if (name === 'NotAllowedError' || name === 'PermissionDeniedError' || name === 'SecurityError') {
        setErrorDetail(tx('Microphone permission was denied. Allow microphone access or continue using text chat.'));
      } else if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
        setErrorDetail(tx('No microphone was found on this device. You can continue using text chat.'));
      } else {
        setErrorDetail(tx('Could not access your microphone. Please check permissions or use text chat.'));
      }
      setPhase('error');
      return false;
    }
  }, [setOrbLevel]);

  const startListeningSession = useCallback(async () => {
    if (startingRef.current || recognitionRef.current) return;
    const Recognition =
      (window as Window & { webkitSpeechRecognition?: new () => SpeechRecognitionLike; SpeechRecognition?: new () => SpeechRecognitionLike }).SpeechRecognition ||
      (window as Window & { webkitSpeechRecognition?: new () => SpeechRecognitionLike }).webkitSpeechRecognition;

    stopSpeechOutput();
    setMuted(false);
    setErrorDetail('');
    setTranscript('');
    transcriptRef.current = '';
    submittedForSessionRef.current = false;

    if (!Recognition) {
      setPhase('error');
      setErrorDetail(tx('Voice recognition is not supported in this browser. Switch to text chat or try a supported browser.'));
      return;
    }

    startingRef.current = true;
    const micReady = await startMicMeter();
    if (!micReady || !mountedRef.current) {
      startingRef.current = false;
      return;
    }

    try {
      const recognition = new Recognition();
      recognition.lang = getSpeechLang();
      recognition.interimResults = true;
      recognition.continuous = false;
      recognitionRef.current = recognition;
      setPhase('listening');
      setOrbLevel(0.22);

      let latestFinal = '';
      recognition.onresult = (event) => {
        if (!mountedRef.current) return;
        let interim = '';
        let finalText = '';
        for (let i = 0; i < event.results.length; i += 1) {
          const item = event.results[i];
          const textPart = item?.[0]?.transcript || '';
          if (item?.isFinal) {
            finalText += `${textPart} `;
          } else {
            interim += `${textPart} `;
          }
        }
        const combined = `${finalText}${interim}`.trim();
        transcriptRef.current = combined;
        setTranscript(combined);
        if (combined) {
          setOrbLevel(0.55);
        }
        if (finalText.trim() && !submittedForSessionRef.current) {
          submittedForSessionRef.current = true;
          latestFinal = finalText.trim();
          void processTranscript(latestFinal);
        }
      };

      recognition.onerror = (event) => {
        if (!mountedRef.current) return;
        const code = event?.error || '';
        stopRecognition();
        stopAudioMeter();
        if (code === 'not-allowed' || code === 'service-not-allowed') {
          setErrorDetail(tx('Microphone permission was denied. Allow microphone access or continue using text chat.'));
          setPhase('error');
        } else if (code === 'audio-capture') {
          setErrorDetail(tx('No microphone was found on this device. You can continue using text chat.'));
          setPhase('error');
        } else if (code === 'no-speech') {
          setErrorDetail(tx('No speech was detected. Tap Try Again and speak clearly.'));
          setPhase('error');
        } else if (code !== 'aborted') {
          setErrorDetail(tx('Voice input was interrupted. Tap Try Again or switch to text chat.'));
          setPhase('error');
        }
      };

      recognition.onend = () => {
        if (!mountedRef.current) return;
        const spoken = transcriptRef.current.trim();
        recognitionRef.current = null;
        startingRef.current = false;
        if (!submittedForSessionRef.current && spoken) {
          submittedForSessionRef.current = true;
          void processTranscript(spoken);
        } else if (!submittedForSessionRef.current) {
          stopAudioMeter();
          setPhase((current) => (current === 'listening' ? 'ready' : current));
        }
      };

      recognition.start();
      startingRef.current = false;
    } catch {
      startingRef.current = false;
      stopAllVoiceHardware();
      setPhase('error');
      setErrorDetail(tx('Could not start voice recognition. Please try again or switch to text chat.'));
    }
  }, [processTranscript, setOrbLevel, startMicMeter, stopAllVoiceHardware, stopAudioMeter, stopRecognition, stopSpeechOutput]);

  useEffect(() => {
    mountedRef.current = true;
    const bootTimer = window.setTimeout(() => {
      if (mountedRef.current) {
        void startListeningSession();
      }
    }, 220);
    return () => {
      mountedRef.current = false;
      window.clearTimeout(bootTimer);
      stopAllVoiceHardware();
    };
  }, [startListeningSession, stopAllVoiceHardware]);

  const handleToggleMic = () => {
    if (phase === 'processing') return;
    if (phase === 'listening') {
      const captured = transcriptRef.current.trim();
      if (captured && !submittedForSessionRef.current) {
        submittedForSessionRef.current = true;
        void processTranscript(captured);
        return;
      }
      stopRecognition();
      stopAudioMeter();
      setMuted(true);
      setPhase('ready');
      return;
    }
    // Interrupt assistant speech or restart from ready/completed/error
    void startListeningSession();
  };

  const handleEndVoice = () => {
    stopAllVoiceHardware();
    onEndVoice();
  };

  const statusHeading = (() => {
    switch (phase) {
      case 'ready':
        return tx('How can I help you?');
      case 'listening':
        return tx('Listening...');
      case 'processing':
        return tx('Understanding your request...');
      case 'responding':
        return tx('Daily Utility Assistant is responding...');
      case 'completed':
        return tx('Response completed');
      case 'error':
        return tx('Microphone unavailable');
    }
  })();

  const statusSubtitle = (() => {
    switch (phase) {
      case 'ready':
        return muted ? tx('Microphone muted. Tap the mic to speak.') : tx("Speak naturally. I'm listening.");
      case 'listening':
        return transcript ? transcript : tx('Listening to your voice…');
      case 'processing':
        return transcript || tx('Checking Daily Utility services and bookings…');
      case 'responding':
        return tx('Speaking reply aloud…');
      case 'completed':
        return tx('Tap the microphone to ask another question.');
      case 'error':
        return errorDetail;
    }
  })();

  return (
    <div className="voice-mode-container" ref={orbStageRef} data-voice-phase={phase}>
      <div className="voice-orb-stage">
        <div className={`voice-orb voice-orb--${phase}`} aria-hidden="true">
          <span className="voice-orb-glow" />
          <span className="voice-orb-ring voice-orb-ring--outer" />
          <span className="voice-orb-ring voice-orb-ring--inner" />
          <span className="voice-orb-particles">
            <i />
            <i />
            <i />
            <i />
          </span>
          <span className="voice-orb-core">
            <span className="voice-orb-waves">
              <i />
              <i />
              <i />
              <i />
              <i />
            </span>
          </span>
        </div>

        <div className="voice-status-block" aria-live="polite">
          <h3 className="voice-status-title">{statusHeading}</h3>
          <p className={`voice-status-subtitle ${phase === 'listening' && transcript ? 'is-transcript' : ''}`}>
            {statusSubtitle}
          </p>
        </div>

        {replyText && (phase === 'responding' || phase === 'completed') && (
          <div className="voice-reply-box">
            <p>{replyText}</p>
            {replyActions.length > 0 && (
              <div className="assistant-action-links">
                {replyActions.map((action) => (
                  <button
                    key={action.path + action.label}
                    type="button"
                    className="assistant-action-btn"
                    onClick={() => {
                      stopAllVoiceHardware();
                      onOpenAction(action.path);
                    }}
                  >
                    {action.label} <ArrowRight size={13} />
                  </button>
                ))}
              </div>
            )}
            {phase === 'completed' && ttsSupported && (
              <button
                type="button"
                className="assistant-listen-btn"
                onClick={() => startSpeakingResponse(replyText)}
              >
                <Volume2 size={13} /> {tx('Replay')}
              </button>
            )}
          </div>
        )}

        {phase === 'error' && (
          <div className="voice-error-actions">
            <button type="button" className="voice-retry-btn" onClick={() => void startListeningSession()}>
              <RotateCcw size={14} /> {tx('Try Again')}
            </button>
            <button type="button" className="voice-text-fallback-btn" onClick={handleEndVoice}>
              <Keyboard size={14} /> {tx('Switch to text chat')}
            </button>
          </div>
        )}
      </div>

      <div className="voice-controls-bar" role="group" aria-label={tx('Voice controls')}>
        <button
          type="button"
          className="voice-ctrl-secondary"
          aria-label={tx('Switch to text chat')}
          title={tx('Switch to text chat')}
          onClick={handleEndVoice}
        >
          <Keyboard size={18} />
        </button>

        <button
          type="button"
          className={`voice-ctrl-mic ${phase === 'listening' ? 'is-active' : ''}`}
          aria-label={
            phase === 'listening'
              ? tx('Mute microphone')
              : phase === 'responding'
                ? tx('Interrupt and speak')
                : tx('Unmute microphone')
          }
          onClick={handleToggleMic}
          disabled={phase === 'processing'}
        >
          {phase === 'listening' ? <MicOff size={22} /> : <Mic size={22} />}
        </button>

        <button
          type="button"
          className="voice-ctrl-end"
          aria-label={tx('End Voice')}
          onClick={handleEndVoice}
        >
          <PhoneOff size={18} />
          <span>{tx('End Voice')}</span>
        </button>
      </div>
    </div>
  );
}
