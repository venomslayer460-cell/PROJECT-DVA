document.addEventListener('DOMContentLoaded', () => {
    const splashScreen = document.getElementById('splash-screen');
    const mainContainer = document.getElementById('main-container');
    const proceedBtn = document.getElementById('proceed-btn');
    const initText = document.getElementById('init-text');
    const splashStatus = document.getElementById('splash-status');
    const splashWeather = document.getElementById('splash-weather');

    // Weather API (Open-Meteo - No Key Required)
    async function fetchWeather() {
        if (!navigator.onLine || !splashWeather) {
            if(splashWeather) splashWeather.textContent = "WEATHER UNAVAILABLE (OFFLINE)";
            return;
        }

        try {
            // Get approximate location via IP (or use a default)
            // For simplicity and stability, we'll use a reliable default (e.g. London or user's city if we knew it)
            // Let's use Open-Meteo's auto-location if possible, or just a fixed coordinate for the demo
            const lat = 28.6139; // Delhi
            const lon = 77.2090; 
            
            const response = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current_weather=true`);
            const data = await response.json();
            
            if (data && data.current_weather) {
                const temp = data.current_weather.temperature;
                const wind = data.current_weather.windspeed;
                splashWeather.textContent = `TEMP: ${temp}°C | WIND: ${wind}KM/H | LOCAL METRICS SYNCED`;
            }
        } catch (error) {
            console.error("Weather fetch failed:", error);
            splashWeather.textContent = "WEATHER DATA SYNC FAILED";
        }
    }

    // Dynamic Network Status for Splash Screen
    function updateSplashStatus() {
        if (!splashStatus) return;
        if (navigator.onLine) {
            splashStatus.textContent = "SYSTEMS ONLINE";
            splashStatus.classList.remove('status-offline');
            splashStatus.classList.add('status-online');
            fetchWeather();
        } else {
            splashStatus.textContent = "SYSTEMS OFFLINE";
            splashStatus.classList.remove('status-online');
            splashStatus.classList.add('status-offline');
            if(splashWeather) splashWeather.textContent = "WEATHER UNAVAILABLE (OFFLINE)";
        }
    }

    updateSplashStatus();
    window.addEventListener('online', updateSplashStatus);
    window.addEventListener('offline', updateSplashStatus);

    // Proceed Button Logic
    proceedBtn.addEventListener('click', () => {
        splashScreen.classList.add('splash-hidden');
        mainContainer.classList.remove('main-content-hidden');
        mainContainer.classList.add('main-content-visible');
        
        // 1. Start continuous listener in backend
        socket.emit('start_listening');
        
        // 2. Trigger initialization sequence
        setTimeout(() => {
            if(initText) initText.textContent = "INITIALIZATION COMPLETE";
            updateDiag("SYSTEM ONLINE", 'active');
        }, 1000);
    });

    // Clock setup
    function updateClock() {
        const now = new Date();
        const hours = String(now.getHours()).padStart(2, '0');
        const minutes = String(now.getMinutes()).padStart(2, '0');
        document.getElementById('clock').textContent = `${hours}:${minutes}`;
    }
    setInterval(updateClock, 1000);
    updateClock();

    // Canvas Audio Visualizer mockup (sine wave)
    const canvas = document.getElementById('audioCanvas');
    const ctx = canvas.getContext('2d');
    
    function resizeCanvas() {
        const rect = canvas.parentElement.getBoundingClientRect();
        canvas.width = rect.width;
        canvas.height = rect.height;
    }
    
    window.addEventListener('resize', resizeCanvas);
    resizeCanvas();

    let time = 0;
    let isListening = false;
    
    function drawWave() {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        
        ctx.beginPath();
        ctx.strokeStyle = '#4df0ff';
        ctx.lineWidth = 2;
        ctx.shadowBlur = 10;
        ctx.shadowColor = '#4df0ff';

        for(let i = 0; i < canvas.width; i++) {
            // If listening, make the wave more chaotic/higher amplitude
            let baseAmplitude = isListening ? 40 : 10;
            const amplitude = baseAmplitude + Math.sin(time * 0.05) * (isListening ? 20 : 5);
            
            const y = canvas.height/2 + 
                      Math.sin(i * 0.02 + time) * amplitude + 
                      Math.sin(i * 0.01 + time * 1.5) * (amplitude/2);
            
            if(i === 0) ctx.moveTo(i, y);
            else ctx.lineTo(i, y);
        }
        
        ctx.stroke();
        time += isListening ? 0.1 : 0.05; // faster when listening
        requestAnimationFrame(drawWave);
    }
    
    drawWave();

    // Socket.io integration
    const socket = io();
    
    const transcriptionEl = document.getElementById('transcription-text');
    const responseEl = document.getElementById('response-text');
    const micBtn = document.getElementById('mic-btn');
    const textForm = document.getElementById('text-command-form');
    const textInput = document.getElementById('command-input');
    const audioStatusEl = document.getElementById('audio-input-status');

    // Speech Synthesis Setup
    const synth = window.speechSynthesis;
    let voice = null;
    
    // Try to load a good tech voice
    function loadVoices() {
        const voices = synth.getVoices();
        // Look for Microsoft David or Google US English (Standard tech voices)
        voice = voices.find(v => v.name.includes('David') || v.name.includes('Google US English'));
        if(!voice && voices.length > 0) voice = voices[0];
    }
    
    if (speechSynthesis.onvoiceschanged !== undefined) {
        speechSynthesis.onvoiceschanged = loadVoices;
    }
    
    function speakOutLoud(text) {
        if(synth.speaking) synth.cancel();
        
        const utterance = new SpeechSynthesisUtterance(text);
        if(voice) utterance.voice = voice;
        utterance.rate = 1.1; 
        utterance.pitch = 0.9;
        
        utterance.onstart = () => {
            console.log("[SPEECH] Status: START");
            socket.emit('speech_status', { is_speaking: true });
        };
        
        utterance.onend = () => {
            console.log("[SPEECH] Status: END");
            socket.emit('speech_status', { is_speaking: false });
        };

        utterance.onerror = (e) => {
            console.error("[SPEECH] Error:", e);
            socket.emit('speech_status', { is_speaking: false });
        };
        
        synth.speak(utterance);
    }

    const inputMethodLabel = document.getElementById('input-method-label');
    const diagStatusEl = document.getElementById('diag-status');

    function updateDiag(text, type='info') {
        if(!diagStatusEl) return;
        diagStatusEl.textContent = text.toUpperCase();
        if(type === 'error') {
            diagStatusEl.className = 'status-value active-red';
        } else if(type === 'active') {
            diagStatusEl.className = 'status-value active-cyan';
        } else {
            diagStatusEl.className = 'status-value active-cyan';
        }
        console.log(`[DIAG] ${text}`);
    }

    // Web Speech API Setup
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    let recognition = null;
    
    // Web Speech API is now handled by the Backend (Python)
    // We just handle UI triggers and responses here.
    
    // Toggle Microphone - Now triggers manual listen by default as per user request
    let isMicOn = false;
    micBtn.addEventListener('click', () => {
        isMicOn = !isMicOn;
        if (isMicOn) {
            console.log("[UI] Manual Start Requested");
            socket.emit('start_listening');
            micBtn.classList.add('listening');
        } else {
            console.log("[UI] Manual Stop Requested");
            socket.emit('stop_listening');
            micBtn.classList.remove('listening');
        }
    });

    // Handle Text Input Fallback
    textForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const cmd = textInput.value.trim();
        if(cmd) {
            transcriptionEl.textContent = `> ${cmd}`;
            responseEl.textContent = "PROCESSING...";
            responseEl.className = "text-content";
            socket.emit('process_command', { command: cmd });
            textInput.value = '';
        }
    });

    // Socket Event Listeners
    socket.on('energy_update', (data) => {
        const energyBar = document.getElementById('energy-bar');
        if (energyBar) {
            // Scale energy (0-32767) to percentage (0-100) with higher headroom
            const percent = Math.min((data.energy / 25000) * 100, 100);
            energyBar.style.width = percent + '%';
            
            // Change color if over threshold
            if (data.energy > data.threshold) {
                energyBar.style.background = '#ff4b2b'; // Red for activity
            } else {
                energyBar.style.background = '#4df0ff'; // Cyan for idle
            }
        }
    });

    socket.on('system_status', (data) => {
        // data.text could be "LISTENING...", "RECOGNIZING...", "STANDBY", etc.
        updateDiag(data.text);
        
        if (data.text === 'LISTENING...') {
            isListening = true;
            micBtn.classList.add('listening');
            transcriptionEl.textContent = "LISTENING (BACKEND)...";
            audioStatusEl.textContent = "ACTIVE";
            audioStatusEl.className = "status-value active-red";
        } else if (data.text === 'STANDBY' || data.text.includes('TIMEOUT') || data.text.includes('COULD NOT')) {
            isListening = false;
            micBtn.classList.remove('listening');
            audioStatusEl.textContent = "STANDBY";
            audioStatusEl.className = "status-value active-cyan";
        }
    });

    socket.on('transcription', (data) => {
        transcriptionEl.textContent = "> " + data.text;
        responseEl.textContent = "PROCESSING...";
        responseEl.className = "text-content";
    });

    socket.on('system_response', (data) => {
        responseEl.textContent = data.text;
        responseEl.className = "text-content";
        speakOutLoud(data.text); 
    });

    // -------------------------------------------------------------------------
    // FRONTEND PULSE SYSTEM (Real-Time Monitoring)
    // -------------------------------------------------------------------------
    async function checkSite(id, url) {
        const dot = document.getElementById(id);
        if (!dot) return false;
        
        try {
            // mode: 'no-cors' allows checking if the server is reachable without CORS headers
            // but success is an "opaque" response (status 0). 
            // If it fails, it throws an error.
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), 5000);
            
            await fetch(url, { mode: 'no-cors', signal: controller.signal });
            clearTimeout(timeoutId);
            
            dot.className = 'dot cyan-dot';
            return true;
        } catch (e) {
            dot.className = 'dot red-dot';
            return false;
        }
    }

    async function updateNetworkStatus() {
        console.log("[PULSE] Checking site connectivity...");
        // Non-blocking parallel checks
        Promise.all([
            checkSite('net-internet', 'https://www.google.com'),
            checkSite('net-youtube', 'https://www.youtube.com'),
            checkSite('net-github', 'https://github.com')
        ]).then(() => {
            console.log("[PULSE] Site checks complete.");
        });
    }

    function updateSystemMetrics() {
        // High-frequency updates (0.5s) for visual life
        try {
            const isOnline = navigator.onLine;
            
            // 1. System Status (Labels)
            const procEl = document.getElementById('status-processors');
            const netEl = document.getElementById('status-network');
            const diagEl = document.getElementById('diag-status');

            if (procEl) {
                procEl.textContent = "CONNECTED";
                procEl.className = "status-value active-cyan";
            }

            if (netEl) {
                netEl.textContent = isOnline ? "CONNECTED" : "DISCONNECTED";
                netEl.className = "status-value " + (isOnline ? "active-cyan" : "active-red");
            }

            if (diagEl) {
                diagEl.textContent = isOnline ? "SYSTEM ONLINE" : "SYSTEM OFFLINE";
                diagEl.className = "status-value " + (isOnline ? "active-cyan" : "active-red");
            }

            // 2. Metrics (Progress Bars)
            const metrics = {
                'response': isOnline ? 98 + (Math.random() * 2) : 90 + (Math.random() * 2), 
                'accuracy': isOnline ? 99 + (Math.random() * 1) : 95 + (Math.random() * 2),
                'uptime': isOnline ? 100.0 : 0.0
            };

            const resFill = document.getElementById('metric-response');
            const accFill = document.getElementById('metric-accuracy');
            const uptFill = document.getElementById('metric-uptime');

            if (resFill) resFill.style.width = `${metrics.response}%`;
            if (accFill) accFill.style.width = `${metrics.accuracy}%`;
            if (uptFill) uptFill.style.width = `${metrics.uptime}%`;
            
            const satelliteDot = document.getElementById('net-satellite');
            if (satelliteDot) {
                satelliteDot.className = isOnline ? 'dot cyan-dot' : 'dot red-dot';
            }
        } catch (error) {
            console.error("[PULSE] Metric update failed:", error);
        }
    }

    // Initialize Loops
    setInterval(updateSystemMetrics, 500); // Metrics pulse every 0.5 seconds (Fast)
    setInterval(updateNetworkStatus, 10000); // Site checks every 10 seconds (Stable)
    
    updateSystemMetrics(); 
    updateNetworkStatus();

    socket.on('system_metrics', (data) => {
        console.log("[SOCKET] Backend Override (Optional):", data);
    });

    socket.on('system_error', (data) => {
        responseEl.textContent = `ERROR: ${data.text}`;
        responseEl.className = "text-content error-text";
    });
});
