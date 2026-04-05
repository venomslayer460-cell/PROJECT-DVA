try:
    from flask import Flask, render_template # type: ignore
    from flask_socketio import SocketIO # type: ignore
    from core_assistant import AssistantCore # type: ignore
except ImportError as err:
    print(f"[CRITICAL] Dependency Error: {err}. Please ensure you are using the correct Virtual Environment.")
    raise

# Set paths relative to this file's location in the web/ folder
app = Flask(__name__, 
            template_folder='templates',
            static_folder='static')
app.config['SECRET_KEY'] = 'secret_dva_99'
socketio = SocketIO(app, async_mode='threading', cors_allowed_origins='*', logger=False, engineio_logger=False)

# Initialize the core assistant logic
assistant = AssistantCore(callback=None)

def socket_callback(event_name, data):
    """Callback function to pass events from Python to the Javascript frontend"""
    socketio.emit(event_name, data)

# Assign the callback after initialization
print("[SERVER] Linking assistant callback...")
assistant.callback = socket_callback

@app.route('/')
def index():
    return render_template('index.html')

@socketio.on('connect')
def test_connect():
    print("Client connected!")
    # Send a status update instead of a full response to avoid redundant speech
    socketio.emit('system_status', {'text': 'STANDBY'})

@socketio.on('disconnect')
def test_disconnect():
    print('Client disconnected')

@socketio.on('process_command')
def handle_process_command(data):
    command = data.get('command', '')
    print(f"Received command: {command}")
    
    # Process commands in a background task so long operations (like wikipedia search) 
    # don't block the websocket server
    socketio.start_background_task(assistant.process_command, command)

@socketio.on('start_listening')
def handle_start_listening():
    print("Backend continuous listener requested...")
    socketio.start_background_task(assistant.start_listening)

@socketio.on('speech_status')
def handle_speech_status(data):
    is_speaking = data.get('is_speaking', False)
    assistant.is_speaking = is_speaking

@socketio.on('stop_listening')
def handle_stop_listening():
    print("Stopping backend listener...")
    assistant.stop_listening = True


if __name__ == '__main__':
    print("Starting Desktop Voice Assistant Server...")
    # Use socketio.run instead of app.run for websocket support
    socketio.run(app, debug=True, port=5000, host='127.0.0.1')
