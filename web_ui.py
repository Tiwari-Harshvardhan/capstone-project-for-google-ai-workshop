from flask import Flask, request, jsonify, send_from_directory
import asyncio
import os

# Import the project module which constructs the agents and runners
# `main_new.py` creates `dispatcher_runner`, `session_service`, etc. at module scope.
# Use a file-location import to avoid ModuleNotFoundError when running the script
import importlib.util
import importlib.machinery

main_new = None
try:
    # Try multiple locations to find main_new.py: script directory and current working directory
    script_dir = os.path.dirname(__file__) or ''
    cwd = os.getcwd()
    tried = []
    for base in (script_dir, cwd):
        if not base:
            continue
        main_path = os.path.join(base, 'main_new.py')
        tried.append(main_path)
        if os.path.exists(main_path):
            spec = importlib.util.spec_from_file_location('main_new', main_path)
            main_new = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(main_new)
            break

    if main_new is None:
        # fallback to normal import (if module is on sys.path)
        try:
            import main_new as main_new
        except Exception as e:
            # Provide a detailed error explaining where we looked
            import sys
            raise ModuleNotFoundError(
                f"Could not import 'main_new'. Tried paths: {tried}. sys.path={sys.path}. Original error: {e}"
            )
except Exception:
    # re-raise with traceback for visibility
    raise

app = Flask(__name__, static_folder='static', static_url_path='/static')


def run_dispatch(prompt: str):
    """Synchronously run the dispatcher_runner with the given prompt and return response."""
    async def _run():
        try:
            # Ensure a session exists for dispatcher
            try:
                session = await main_new.session_service.create_session(app_name='DispatcherApp', user_id='web_user', session_id='web')
            except Exception:
                session = await main_new.session_service.get_session(app_name='DispatcherApp', user_id='web_user', session_id='web')

            query_content = main_new.types.Content(role='user', parts=[main_new.types.Part(text=prompt)])
            final_text = None
            async for event in main_new.dispatcher_runner.run_async(user_id='web_user', session_id=session.id, new_message=query_content):
                if event.is_final_response() and event.content and event.content.parts:
                    candidate = event.content.parts[0].text
                    if candidate and candidate != 'None':
                        final_text = candidate

            return {"response": final_text}
        except Exception as e:
            return {"error": str(e)}

    return asyncio.run(_run())


@app.route('/')
def index():
    return send_from_directory('static', 'chat.html')


@app.route('/api/chat', methods=['POST'])
def chat_api():
    data = request.get_json() or {}
    message = data.get('message') or ''
    if not message:
        return jsonify({'error': 'No message provided'}), 400

    result = run_dispatch(message)
    return jsonify(result)


if __name__ == '__main__':
    # Default host and port
    port = int(os.environ.get('WEB_UI_PORT', '8501'))
    print(f'Starting web UI on http://127.0.0.1:{port} — open in your browser')
    app.run(host='127.0.0.1', port=port)
