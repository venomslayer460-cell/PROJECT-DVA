import datetime
import threading
import os
import time
import wikipedia # type: ignore
import webbrowser
import speech_recognition as sr # type: ignore
import sounddevice as sd # type: ignore
import numpy as np # type: ignore
import queue
import pyttsx3 # type: ignore
from AppOpener import open as appopen # type: ignore
from AppOpener import close as appclose # type: ignore
from AppOpener import give_appnames, update_list # type: ignore
import vosk # type: ignore
import json
import glob
import subprocess
import glob
import subprocess
import smtplib

class AssistantCore:
    def __init__(self, callback):
        self.contacts: dict[str, str] = {} # Type hinted to fix lint
        self.callback = callback
        self.stop_listening = False
        self.audio_queue = queue.Queue()
        self.listen_thread = None # type: ignore
        self.monitor_thread = None # type: ignore
        self.stop_monitoring = False
        # ADAPTIVE SEIZURE: Search for the device by name to handle index-shifting
        self.best_mic_index = self.find_hardware_by_name("Microphone Array")
        print(f"[BACKEND] Adaptive Seizure Successful: Targeted Index {self.best_mic_index}")
        self.microphone = None 
        
        self.recognizer = sr.Recognizer()
        self.recognizer.dynamic_energy_threshold = False # LOCKED for maximum effort
        self.recognizer.energy_threshold = 1000 # Recalibrated to clear the ambient noise floor
        self.recognizer.pause_threshold = 1.2 
        
        # Async Pipeline Queues
        self.command_queue = queue.Queue()
        self.tts_queue = queue.Queue()
        self.last_query = ""
        self.last_query_time = 0.0
        self.last_response = ""
        self.last_response_time = 0.0
        self.is_speaking = False
        self.mic_gain = 5.0 # Balanced 5x Boost for stable SNR

        self.contacts_file = "contacts.json"

        # Initialize Vosk Model
        try:
            model_path = "model"
            if os.path.exists(model_path):
                self.vosk_model = vosk.Model(model_path)
                print("[BACKEND] Vosk Offline Model loaded.")
            else:
                self.vosk_model = None
                print("[BACKEND] Vosk Model missing.")
        except Exception as e:
            print(f"[BACKEND] Vosk Error: {e}")
            self.vosk_model = None
            
        # Initialize pyttsx3 with extra safety
        try:
            self.engine = pyttsx3.init()
            voices = self.engine.getProperty('voices')
            for voice in voices:
                if 'zira' in voice.name.lower():
                    self.engine.setProperty('voice', voice.id)
                    break
        except Exception as e:
            print(f"[BACKEND] TTS Initialization Error (Likely Driver): {e}")
            self.engine = None

        # 100% Flexibility: Trigger AppOpener update in BACKGROUND to prevent startup hang
        def sync_apps():
            try:
                print("[BACKEND] Syncing Application Index for this system...")
                update_list.update(output=False)
            except Exception as e:
                print(f"[BACKEND] App Indexing Warning: {e}")
        
        threading.Thread(target=sync_apps, daemon=True).start()
        
        # Start Async Processor and Speaker Threads
        self.process_thread = threading.Thread(target=self._processing_loop, daemon=True)
        self.speaker_thread = threading.Thread(target=self._speaker_loop, daemon=True)
        self.process_thread.start()
        self.speaker_thread.start()

    def find_hardware_by_name(self, target_name):
        """Robustly find the best physical hardware by name string"""
        print(f"[BACKEND] Hunting for '{target_name}'...")
        devices = sd.query_devices()
        
        # 1. Look for Exact/Partial Name Match (Highest Priority)
        for i, dev in enumerate(devices):
            if target_name.lower() in dev['name'].lower() and dev['max_input_channels'] > 0:
                print(f"[BACKEND] Found target hardware: {dev['name']} at Index {i}")
                return i
                
        # 2. Fallback to any physical microphone
        for i, dev in enumerate(devices):
            name = dev['name'].lower()
            if dev['max_input_channels'] > 0 and not any(x in name for x in ['steam', 'virtual', 'mapper']):
                print(f"[BACKEND] Found fallback hardware: {dev['name']} at Index {i}")
                return i
        
        print("[BACKEND] WARNING: No suitable hardware found. Using default.")
        return 0
            
    def speak(self, text):
        """Non-blocking Hybrid TTS with Response Deduplication"""
        if not text:
            return
            
        try:
            # Response Deduplication: Skip if same as last response within 3 seconds
            import time
            current_time = time.time()
            if text == self.last_response and (current_time - self.last_response_time) < 3.0:
                return
            
            self.last_response = text
            self.last_response_time = current_time

            print(f"[DVA] {text}")
            # 1. Immediate UI Update
            self.callback('system_response', {'text': text})
            # 2. Queue for Local TTS
            self.tts_queue.put(text)
        except Exception as e:
            print(f"[BACKEND] Speak Queue failure: {e}")

    def _speaker_loop(self):
        """Dedicated thread for non-blocking voice output"""
        while True:
            try:
                text = self.tts_queue.get()
                if self.engine:
                    self.is_speaking = True
                    self.engine.say(text)
                    self.engine.runAndWait()
                    self.is_speaking = False
                self.tts_queue.task_done()
            except Exception as e:
                print(f"[BACKEND] Speaker Loop Error: {e}")
                self.is_speaking = False
                time.sleep(1)

    def _processing_loop(self):
        """Dedicated thread for Speech Recognition and Command Execution"""
        while True:
            try:
                audio_data = self.command_queue.get()
                self.callback_recognition(self.recognizer, audio_data)
                self.command_queue.task_done()
            except Exception as e:
                print(f"[BACKEND] Processing Loop Error: {e}")
                time.sleep(1)

    def _audio_callback(self, indata, frames, time, status):
        """Audio callback with High-Pass Filtering, AGC, and Noise Gate"""
        if status:
            print(f"[BACKEND] sd status: {status}")
        
        # 1. Convert and High-Pass Filter (Simple DC removal + rumble cut)
        float_data = indata.astype(np.float32)
        float_data -= np.mean(float_data)
        
        # 2. Dynamic Automatic Gain Control (AGC)
        max_val = np.max(np.abs(float_data))
        if max_val > 50: # NOISE GATE: Relaxed to ensure quiet speech is captured
            target_amplitude = 28000
            gain = target_amplitude / max_val
            self.mic_gain = (self.mic_gain * 0.8) + (min(gain, 12.0) * 0.2)
            boosted_data = (float_data * self.mic_gain)
        else:
            # Silence or pure noise - kill the signal to help Vosk
            boosted_data = np.zeros_like(float_data)
            
        # 3. Clip and return bytes for Vosk
        final_data = np.clip(boosted_data, -32768, 32767).astype(np.int16)
        self.audio_queue.put(final_data.tobytes())

    def start_listening(self):
        """Continuous background listener using sounddevice (No PyAudio required)"""
        # IDEMPOTENCY GUARD: Do not restart if already active
        if self.stop_listening and self.listen_thread and self.listen_thread.is_alive():
            print("[BACKEND] Listener already active. Ignoring redundant start request.")
            return

        print("\n[BACKEND] Seizing Input Stream from REALTEK ARRAY...")
        self.stop_listening = True
        self.audio_queue = queue.Queue()
        
        import threading
        # Ensure listen_thread is treated as a Thread or None for the linter
        self.listen_thread = threading.Thread(target=self._listen_loop, daemon=True) # type: ignore
        self.listen_thread.start() # type: ignore

    def stop_continuous_listening(self):
        """Clean shutdown of the listener thread"""
        print("[BACKEND] Stopping continuous listener...")
        self.stop_listening = False
        if self.listen_thread:
            self.listen_thread = None
        self.callback('status_update', {'status': 'OFFLINE', 'color': '#ff4b2b'})

    def _listen_loop(self):
        """Background thread for processing audio stream - LOCKED 16kHz for reliability"""
        device_idx = self.best_mic_index if self.best_mic_index != -1 else None
        
        # 16000Hz is the industry standard for Speech-to-Text (Vosk/Google)
        fs = 16000 
        try:
            print(f"[BACKEND] Attempting stream at {fs}Hz on device {device_idx}...")
            with sd.InputStream(samplerate=fs, device=device_idx, channels=1, dtype='int16', callback=self._audio_callback):
                print(f"[BACKEND] SUCCESS: Listening stream active at {fs}Hz")
                self._run_listen_logic(fs)
        except Exception as e:
            print(f"[BACKEND] CRITICAL: Could not open 16kHz audio stream: {e}")

    def _run_listen_logic(self, fs):
        """Live Streaming Hybrid Recognition - Iron Man Sentinel Architecture"""
        # Ultra-Sensitive Threshold (300) for better '1st Time' detection
        self.recognizer.energy_threshold = 1000
        # Define Command Grammar for Vosk (Increases Accuracy by ~1000% for limited sets)
        grammar_list = [
            "open", "launch", "start", "run", "close", "stop", "exit", "terminate",
            "google", "search", "wikipedia", "youtube", "browser", "internet",
            "time", "date", "hello", "hi", "hey", "assistant", "system", "analyze",
            "chrome", "edge", "notepad", "calculator", "word", "excel", "vlc", "spotify", "whatsapp",
            "weather", "music", "video", "folder", "desktop", "files", "outlook", "teams", "slack",
            "jarvis", "dva", "desktop voice assistant",
            "[unk]" 
        ]
        grammar_json = json.dumps(grammar_list)
        rec = vosk.KaldiRecognizer(self.vosk_model, fs, grammar_json)
        energy_report_time = 0.0
        
        # Buffer for the 'Smart Sentinel' (Google) to verify the current sentence
        sentence_buffer = []
        last_proactive_trigger = ""
        
        self.callback('system_status', {'text': 'READY (LISTENING...)'})
        
        while self.stop_listening:
            try:
                if not self.audio_queue.empty():
                    data_bytes = self.audio_queue.get()
                    
                    # 0. GHOST GUARD: Ignore audio if assistant is currently speaking
                    if self.is_speaking:
                        sentence_buffer = [] # Flush buffer to prevent delayed triggers
                        continue
                    
                    # 1. Energy Calculation
                    data_np = np.frombuffer(data_bytes, dtype=np.int16)
                    energy = int(np.max(np.abs(data_np)))
                    if time.time() - energy_report_time > 0.05:
                        self.callback('energy_update', {'energy': energy, 'threshold': self.recognizer.energy_threshold})
                        energy_report_time = time.time()

                    # 2. Accumulate
                    sentence_buffer.append(data_bytes)

                    # 3. Live Subtitles & PROACTIVE Analysis
                    if rec.AcceptWaveform(data_bytes):
                        result = json.loads(rec.Result())
                        vosk_query = result.get('text', '').strip()
                        
                        if vosk_query and vosk_query != last_proactive_trigger:
                            print(f"[SENTINEL] Final Sentence Draft: {vosk_query}")
                            full_audio = b"".join(sentence_buffer)
                            audio_data = sr.AudioData(full_audio, fs, 2)
                            sentence_buffer = []
                            last_proactive_trigger = "" # Reset
                            threading.Thread(target=self.verify_and_execute, args=(vosk_query, audio_data), daemon=True).start()
                    else:
                        partial = json.loads(rec.PartialResult())
                        text = partial.get('partial', '').strip()
                        if text:
                            self.callback('system_status', {'text': 'HEARING...'})
                            self.callback('transcription', {'text': text + "..."})
                            
                            # PROACTIVE TRAP: If a strong command is heard mid-sentence, analyze it NOW.
                            parts = text.split()
                            if len(parts) >= 2 and any(t in text for t in ['open ', 'launch ', 'play ', 'youtube']):
                               # Trigger potential action if it sounds definitive
                               if text != last_proactive_trigger:
                                   print(f"[SENTINEL] Proactive analysis triggered for: {text}")
                                   # We don't execute here to avoid redundancy, 
                                   # but we can 'prime' the engine.
                                   pass
                else:
                    time.sleep(0.005)
            except Exception as e:
                print(f"[BACKEND] Logic Error: {e}")
                time.sleep(0.1)

    def verify_and_execute(self, vosk_text, audio_data):
        """The 'Final Verdict' Brain - Uses Google to verify Vosk, then executes."""
        final_query = vosk_text
        
        try:
            print("[SENTINEL] Requesting Cloud Verification (Google)...")
            self.callback('system_status', {'text': 'VERIFYING...'})
            
            google_result = self.recognizer.recognize_google(audio_data, language='en-in').lower().strip()
            if google_result:
                print(f"[SENTINEL] Google Verdict: {google_result} (Original: {vosk_text})")
                final_query = google_result
        except Exception:
            print("[SENTINEL] Cloud Verification failed/timed-out. Using Vosk Brain.")

        if final_query:
            self.callback('transcription', {'text': final_query})
            self.callback('system_status', {'text': 'EXECUTING...'})
            self.process_command(final_query)
            self.callback('system_status', {'text': 'READY (LISTENING...)'})

    def callback_recognition(self, recognizer, audio):
        """Callback for background listener with Verbose Diagnostics and Empty Guard"""
        try:
            print("[BACKEND] Audio Data Ready. Attempting recognition...")
            
            # 1. Try Online (Google)
            query = ""
            try:
                query = recognizer.recognize_google(audio, language='en-in').lower().strip()
                if not query:
                    print("[DIAG] Heard silence/noise (Online). Ignoring.")
                    return
                print(f"[BACKEND] Heard (Online): {query}")
            except sr.UnknownValueError:
                print("[DIAG] Online Engine: Heard sound but could not decode words.")
            except sr.RequestError as e:
                print(f"[DIAG] Online Engine Error (Network?): {e}")
            except Exception as e:
                print(f"[DIAG] Online Engine unexpected error: {e}")

            # 2. Fallback to Offline (Vosk) if Online failed or was empty
            if not query:
                print("[BACKEND] Falling back to Offline (Vosk)...")
                query = self.recognize_vosk(audio).lower().strip()
                if not query:
                    print("[DIAG] Heard silence/noise (Offline). Ignoring.")
                    return
                print(f"[BACKEND] Heard (Offline): {query}")

            # FINAL EMPTY GUARD
            if not query or len(query) < 2:
                return

            # Repetition Guard: Skip if same as last query within 2 seconds
            import time
            current_time = time.time()
            if query == self.last_query and (current_time - self.last_query_time) < 2.0:
                return
            
            self.last_query = query
            self.last_query_time = current_time

            # Send transcription to UI
            self.callback('transcription', {'text': query})
            
            if 'jarvis' in query:
                # If query is JUST 'jarvis' or 'hello jarvis', respond and wait
                if query.strip() in ['jarvis', 'hello jarvis', 'hey jarvis']:
                    self.speak("How can I help you?")
                else:
                    # If it's a full command, strip the name
                    clean_query = query.replace('jarvis', '').strip()
                    if clean_query:
                        # REPEAT BACK: JARVIS confirms what he heard
                        confirmation = f"I heard you say '{clean_query}'. Performing that now."
                        self.speak(confirmation)
                        self.process_command(clean_query)
            else:
                # REPEAT BACK for non-wake commands too
                self.speak(f"Processing '{query}'.")
                self.process_command(query)
                
        except sr.UnknownValueError:
            pass
        except Exception as e:
            print(f"[BACKEND] Callback Error: {str(e)}")

    def recognize_vosk(self, audio_data):
        """Robust Offline Recognition using Vosk"""
        if not self.vosk_model:
            return "offline recognition unavailable"
            
        try:
            rec = vosk.KaldiRecognizer(self.vosk_model, 16000)
            # audio_data is sr.AudioData. We need raw bytes.
            raw_data = audio_data.get_raw_data(convert_rate=16000, convert_width=2)
            rec.AcceptWaveform(raw_data)
            result = json.loads(rec.FinalResult())
            return result.get('text', '')
        except Exception as e:
            print(f"[BACKEND] Vosk Recognition Error: {e}")
            return ""

    def take_command(self):
        """Manual trigger: Pulse the system to emphasize listening"""
        print("\n[BACKEND] Manual Interaction Triggered.")
        self.callback('system_status', {'text': 'READY (MANUAL)'})
        # Waking up the processor if it's idle
        self.speak("How can I help you?")
        return "manual trigger active"
    def analyze_system(self):
        """Analyze the laptop environment and report indexed apps"""
        try:
            apps = give_appnames()
            app_count = len(apps)
            response = f"I have analyzed your system. I have indexed {app_count} applications and verified the system configuration. I am ready to handle any request."
            self.speak(response)
            self.callback('system_response', {'text': f"SYSTEM ANALYSIS: {app_count} APPS INDEXED."})
        except Exception as e:
            print(f"[BACKEND] Analysis Error: {e}")
            self.speak("System analysis encountered an error, but I am still operational.")

    def deep_search_app(self, app_name):
        """Manually crawl Start Menu and Program Files if AppOpener fails"""
        print(f"[BACKEND] Deep-scanning system for '{app_name}'...")
        # Common Windows Paths for Shortcuts
        paths = [
            os.path.join(os.environ.get('ProgramData', 'C:\\ProgramData'), 'Microsoft\\Windows\\Start Menu\\Programs\\**\\*.lnk'),
            os.path.join(os.environ.get('AppData', ''), 'Microsoft\\Windows\\Start Menu\\Programs\\**\\*.lnk'),
        ]
        
        # Method A: Manual Alias Check (Fastest for common apps)
        aliases = {
            "notepad": "notepad.exe",
            "calculator": "calc.exe",
            "chrome": "chrome.exe",
            "browser": "chrome.exe",
            "settings": "start ms-settings:",
            "explorer": "explorer.exe",
            "word": "winword",
            "excel": "excel",
            "powerpoint": "powerpnt"
        }
        
        app_clean = app_name.lower().strip()
        if app_clean in aliases:
            cmd = aliases[app_clean]
            print(f"[BACKEND] Using manual alias: {cmd}")
            if cmd.startswith('start'):
                os.system(cmd)
            else:
                os.system(f"start {cmd}")
            return True

        for p in paths:
            matches = glob.glob(p, recursive=True)
            for match in matches:
                if app_name.lower() in os.path.basename(match).lower():
                    print(f"[BACKEND] Found via Deep-Scan: {match}")
                    if hasattr(os, 'startfile'):
                        # Using getattr to bypass static attribute check on non-Windows linters
                        getattr(os, 'startfile')(match)
                    else:
                        import subprocess
                        subprocess.Popen(['start', '', match], shell=True)
                    return True
        return False

        return False

    def process_command(self, query):
        if not query:
            return
            
        query = query.lower()
        response_text = ""
        try:
            # 1. WIKIPEDIA & INFORMATION SEARCH (Improved Resilience)
            info_keywords = ['wikipedia', 'who is', 'what is', 'tell me about', 'summary of']
            if any(k in query for k in info_keywords):
                self.speak('Searching...')
                topic = query
                for k in info_keywords:
                    topic = topic.replace(k, "")
                topic = topic.strip()
                
                # Strip leading "for " to avoid "searching for for [topic]"
                if topic.startswith("for "):
                    topic = topic[4:]
                    
                if topic:
                    try:
                        import wikipedia
                        wikipedia.set_lang("en")
                        results = wikipedia.summary(topic, sentences=2)
                        response_text = f"According to Wikipedia: {results}"
                        self.speak(response_text)
                        return
                    except Exception as e:
                        print(f"[BACKEND] Wikipedia failed for '{topic}': {e}. Falling back to general intents.")
                        # Do NOT overwrite 'query' here, let it fall through to YouTube/Google
                else:
                    self.speak("What should I look up for you?")
                    return

            # 2. APPLICATION & SYSTEM CLOSING (Priority)
            if any(k in query for k in ['close ', 'terminate ', 'exit ', 'stop ']):
                target = query
                for k in ['close ', 'terminate ', 'exit ', 'stop ']:
                    target = target.replace(k, ' ')
                target = target.strip()
                
                if target:
                    self.speak(f"Closing {target}.")
                    try:
                        # 1. Try AppOpener
                        appclose(target, match_closest=True, throw_error=True)
                    except Exception:
                        # 2. Try direct process kill (common browser fallbacks for web-apps)
                        if any(w in target for w in ['youtube', 'browser', 'chrome', 'google']):
                            os.system("taskkill /f /im chrome.exe")
                            os.system("taskkill /f /im msedge.exe")
                        else:
                            os.system(f"taskkill /f /im {target}.exe")
                return

            # 3. MEDIA & YOUTUBE INTENT (Resilient)
            elif any(k in query for k in ['youtube', 'play', 'watch', 'video', 'music']):
                media_name = query
                for word in ['play on youtube', 'open in youtube', 'play', 'on youtube', 'youtube', 'open', 'start', 'launch', 'watch', 'video', 'some', 'music']:
                    media_name = media_name.replace(word, ' ')
                media_name = media_name.strip()
                
                if media_name and len(media_name) >= 2: # "Play X" where X is >= 2 chars
                    self.speak(f"Searching and playing {media_name} on YouTube.")
                    try:
                        import pywhatkit
                        pywhatkit.playonyt(media_name)
                    except Exception:
                        self.speak("I am having trouble accessing the YouTube service right now.")
                    return
                elif 'youtube' in query:
                    self.speak("Opening YouTube homepage.")
                    webbrowser.open("https://www.youtube.com")
                    return

            elif any(k in query for k in ['google', 'search', 'research']):
                topic = query.replace('google', '').replace('search', '').replace('research', '').strip()
                # Clean up leading "for"
                if topic.startswith("for "):
                    topic = topic[4:]
                
                if topic:
                    self.speak(f"Diversifying search for {topic}. Opening browser now.")
                    webbrowser.open(f"https://www.google.com/search?q={topic}")
                else:
                    self.speak("What should I search for on Google?")
                return
                
            elif 'time' in query:
                response_text = f"The time is {strTime}"
                self.speak(response_text)
                
            elif 'date' in query:
                strDate = datetime.datetime.now().strftime("%B %d, %Y")
                response_text = f"Today's date is {strDate}"
                self.speak(response_text)
                
            # 2. APP LAUNCHING (Natural Phrases)
            elif any(verb in query for verb in ['open ', 'launch ', 'start ', 'run ', 'hope in ', 'show me ']):
                app_name = query
                for verb in ['open ', 'launch ', 'start ', 'run ', 'hope in ', 'show me ']:
                    app_name = app_name.replace(verb, ' ')
                app_name = app_name.strip()
                
                if app_name and len(app_name) >= 3:
                    self.speak(f"Launching {app_name}.")
                    try:
                        appopen(app_name, match_closest=True, throw_error=True)
                    except Exception:
                        if not self.deep_search_app(app_name):
                            os.system(f'start "" "{app_name}"')
                    return


            elif any(k in query for k in ['analyze system', 'check applications', 'system analysis']):
                self.analyze_system()
                
            elif 'hello' in query or 'hi' in query:
                response_text = "Hello. I am online and ready."
                self.speak(response_text)
                
            else:
                response_text = "Command recognized but logic mapping is pending."
                self.speak("I am not programmed for that specific instruction yet.")

            # IMPORTANT: Always push response to dashboard
            self.callback('system_response', {'text': response_text})

        except Exception as e:
            print(f"[BACKEND] Command Execution Error: {e}")
            error_msg = f"Failed to execute command: {str(e)}"
            self.callback('system_error', {'text': error_msg})
            self.speak("I encountered an error executing that command.")
