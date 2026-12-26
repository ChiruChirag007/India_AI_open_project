"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

type SpeechResult = { isFinal: boolean; 0: { transcript: string } };
type Recognition = {
  lang: string; continuous: boolean; interimResults: boolean;
  onresult: ((event: { results: ArrayLike<SpeechResult> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void; stop: () => void; abort: () => void;
};
type RecognitionConstructor = new () => Recognition;
type SpeechWindow = Window & {
  SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor;
};

export default function VoiceInput({ disabled, onTranscript, children }: {
  disabled: boolean; onTranscript: (text: string) => void; children?: ReactNode;
}) {
  const recognition = useRef<Recognition | null>(null);
  const [listening, setListening] = useState(false);
  const [language, setLanguage] = useState("hi-IN");
  const [status, setStatus] = useState("");

  useEffect(() => () => { recognition.current?.abort(); }, []);
  useEffect(() => { if (disabled) recognition.current?.abort(); }, [disabled]);

  function toggle() {
    if (listening) { recognition.current?.stop(); return; }
    const speechWindow = window as SpeechWindow;
    const SpeechRecognition = speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition;
    if (!SpeechRecognition) { setStatus("Speech recognition is unavailable in this browser. Type your message instead."); return; }
    const instance = new SpeechRecognition();
    instance.lang = language; instance.continuous = false; instance.interimResults = false;
    instance.onresult = event => {
      const parts: string[] = [];
      for (let i = 0; i < event.results.length; i++) {
        if (event.results[i].isFinal) parts.push(event.results[i][0].transcript);
      }
      if (parts.length) { onTranscript(parts.join(" ").trim()); setStatus("Transcript ready. Review it before sending."); }
    };
    instance.onerror = event => { setStatus(`Microphone error: ${event.error}. You can still type your message.`); };
    instance.onend = () => { recognition.current = null; setListening(false); };
    recognition.current = instance;
    try { instance.start(); setListening(true); setStatus("Listening…"); }
    catch { recognition.current = null; setListening(false); setStatus("Could not start the microphone."); }
  }

  return <div className="voice-input">
    <div className="voice-controls">
      <button type="button" disabled={disabled} onClick={toggle} aria-pressed={listening}>
        {listening ? "Stop microphone" : "Dictate message"}
      </button>
      <label>Speech language <select value={language} disabled={listening || disabled} onChange={e => setLanguage(e.target.value)}>
        <option value="hi-IN">Hindi / Hinglish</option><option value="en-IN">English (India)</option>
      </select></label>
      {children}
    </div>
    <small>Browser speech recognition may send audio to its speech service.</small>
    {status && <span role="status">{status}</span>}
  </div>;
}
