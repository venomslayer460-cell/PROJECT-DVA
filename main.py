from app import app, socketio # type: ignore

if __name__ == '__main__':
    port = 5000
    try:
        print(f"Starting Voice Assistant on port {port}...")
        # CRITICAL: Use socketio.run to enable WebSocket support
        socketio.run(app, debug=False, port=port, host='127.0.0.1')
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[CRITICAL] Server failed to start: {e}")
