import os
import asyncio
import json
import requests
import subprocess
import time
import tempfile
import warnings
import threading
import asyncio as _asyncio

# Load local API key modules
from config import GOOGLE_API_KEY
from openFDAapi import api as OPENFDA_API_KEY
from fooddataCentralapi import food_api as FDC_API_KEY

# Set environment variables for downstream processes
os.environ.setdefault("GOOGLE_API_KEY", GOOGLE_API_KEY)
os.environ.setdefault("OPENFDA_API_KEY", OPENFDA_API_KEY)
os.environ.setdefault("FDC_API_KEY", FDC_API_KEY)

warnings.filterwarnings("ignore")

# ADK / Google imports (may raise if not installed)
try:
    from google.adk.agents import LlmAgent
    from google.adk.a2a.utils.agent_to_a2a import to_a2a
    from google.adk.agents.remote_a2a_agent import RemoteA2aAgent, AGENT_CARD_WELL_KNOWN_PATH
    from google.adk.models.google_llm import Gemini
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.adk.memory import InMemoryMemoryService
    from google.adk.tools.tool_context import ToolContext
    from google.adk.tools import load_memory, BaseTool
    from google.genai import types
    from google.adk.tools import google_search
except Exception as e:
    print("Missing or broken ADK imports. Make sure required packages are installed:", e)
    raise

# Basic retry options compatible with Google ADK types
retry_config = types.HttpRetryOptions(
    attempts=3,
    initial_delay=1,
    exp_base=2,
    http_status_codes=[429, 500, 503, 504],
)

# Simple BaseTool wrappers to call the REST APIs
class OpenFDATool(BaseTool):
    def __init__(self, name: str, description: str, endpoint: str, api_key: str):
        super().__init__(name=name, description=description)
        self.endpoint = endpoint
        self.api_key = api_key

    async def run_async(self, *, args: dict, tool_context: ToolContext | None = None):
        # Accept either 'search' or 'search_term'
        search_value = args.get("search") or args.get("search_term") or args.get("query")
        params = {
            "search": search_value,
            "limit": args.get("limit", 1),
            "api_key": self.api_key,
        }
        # Filter out None
        params = {k: v for k, v in params.items() if v is not None}
        try:
            resp = requests.get(self.endpoint, params=params, timeout=10)
            resp.raise_for_status()
            try:
                return resp.json()
            except ValueError:
                return {"text": resp.text}
        except Exception as e:
            return {"error": str(e)}


class FdcTool(BaseTool):
    def __init__(self, name: str, description: str, endpoint: str, api_key: str):
        super().__init__(name=name, description=description)
        self.endpoint = endpoint
        self.api_key = api_key

    async def run_async(self, *, args: dict, tool_context: ToolContext | None = None):
        # Compose request body expected by FDC
        body = {}
        # typical param: 'query'
        if "query" in args:
            body["query"] = args["query"]
        # include api_key
        body["api_key"] = self.api_key
        # include any other fields passed
        for k, v in args.items():
            if k not in ("query",):
                body[k] = v
        try:
            resp = requests.post(self.endpoint, json=body, timeout=10)
            resp.raise_for_status()
            try:
                return resp.json()
            except ValueError:
                return {"text": resp.text}
        except Exception as e:
            return {"error": str(e)}

class CaloriesPercentTool(BaseTool):
    """Tool that accepts a food name, fetches calories from FDC, and returns percent of daily value."""
    def __init__(self, name: str, description: str, endpoint: str, api_key: str, daily_value: int = 2000):
        super().__init__(name=name, description=description)
        self.endpoint = endpoint
        self.api_key = api_key
        self.daily_value = daily_value

    async def run_async(self, *, args: dict, tool_context: ToolContext | None = None):
        food_name = args.get("food_name") or args.get("query") or args.get("name")
        if not food_name:
            return {"error": "Please provide a food name via the 'food_name' or 'query' argument."}

        # Query FDC search endpoint for the food name
        body = {"query": food_name, "pageSize": 1, "api_key": self.api_key}
        try:
            r = requests.post(self.endpoint, json=body, timeout=10)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            return {"error": f"FDC request failed: {e}"}

        # Parse calories from FDC response
        calories = None
        foods = data.get("foods") or []
        if foods:
            first = foods[0]
            # FDC may include 'foodNutrients' with nutrientName like 'Energy' or 'Energy (kcal)'
            for nut in first.get("foodNutrients", []) if isinstance(first.get("foodNutrients", []), list) else []:
                name = (nut.get("nutrientName") or "").lower()
                unit = (nut.get("unitName") or "").lower()
                val = nut.get("value")
                if val is None:
                    continue
                # Prefer explicit kcal units or nutrient name containing energy/calorie
                if "energy" in name or "kcal" in unit or "calorie" in name:
                    try:
                        calories = float(val)
                        break
                    except Exception:
                        continue

        if calories is None:
            return {"error": f"Could not determine calories for '{food_name}' from FDC response."}

        percentage = (calories / self.daily_value) * 100
        return {
            "food": food_name,
            "calories": calories,
            "daily_value": self.daily_value,
            "percentage": f"{percentage:.2f}%",
            "message": f"{food_name}: {calories} kcal — {percentage:.2f}% of {self.daily_value} kcal daily value",
        }

# Instantiate tools

drug_tool = OpenFDATool(
    name="drug_label_lookup",
    description="Search OpenFDA drug label",
    endpoint="https://api.fda.gov/drug/label.json",
    api_key=os.environ.get("OPENFDA_API_KEY"),
)

food_tool = FdcTool(
    name="food_lookup",
    description="Search FoodData Central",
    endpoint="https://api.nal.usda.gov/fdc/v1/foods/search",
    api_key=os.environ.get("FDC_API_KEY"),
)

# Shared services
memory_service = InMemoryMemoryService()
session_service = InMemorySessionService()

# In-process history tracking for compaction (keeps a list of message strings per session)
session_histories: dict[str, list[str]] = {}
# Sessions currently undergoing compaction (to avoid duplicate work)
pending_compactions: set[str] = set()

# Create LLM agents that include the REST tools
search_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="search_agent",

    instruction="you can use the google search tool to look up for various symptoms occuring due to nutritional deficiencies ",
    tools=[google_search, load_memory]
    )


drug_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="drug_agent",
    instruction="Use the REST tool to look up drug label info from OpenFDA.",
    tools=[drug_tool, load_memory],
)

nutrition_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="nutrition_agent",
    instruction="Use the REST tool to look up nutrition info from FoodData Central.",
    tools=[food_tool, load_memory],
)

print("Created LLM agents with REST tools and memory")

# Tool and agent for calories percentage calculation (accepts food name)
calories_tool = CaloriesPercentTool(
    name="calories_percentage_counter",
    description="Return percentage of daily calories for a food name (uses FDC).",
    endpoint="https://api.nal.usda.gov/fdc/v1/foods/search",
    api_key=os.environ.get("FDC_API_KEY"),
    daily_value=2000,
)

calorie_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="calorie_agent",
    instruction=("Use the `calories_percentage_counter` tool to fetch calories for a food name "
                 "and return the percentage of daily calories. The user will provide a food name."),
    tools=[calories_tool, food_tool, load_memory],
)

# Write simple uvicorn-importable modules for remote agents (they must be self-contained)
TMP = tempfile.gettempdir()

drug_server_code = f"""
import requests
from google.adk.agents import LlmAgent
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.models.google_llm import Gemini
from google.adk.tools import BaseTool, load_memory
from google.genai import types

class SimpleOpenFDATool(BaseTool):
    def __init__(self, name, description, endpoint, api_key):
        super().__init__(name=name, description=description)
        self.endpoint = endpoint
        self.api_key = api_key
    async def run_async(self, *, args: dict, tool_context=None):
        params = {{
            'search': args.get('search') or args.get('search_term') or args.get('query'),
            'limit': args.get('limit', 1),
            'api_key': '{OPENFDA_API_KEY}',
        }}
        params = {{k:v for k,v in params.items() if v is not None}}
        r = requests.get(self.endpoint, params=params, timeout=10)
        r.raise_for_status()
        try:
            return r.json()
        except ValueError:
            return {{'text': r.text}}

retry_config = types.HttpRetryOptions(attempts=3, initial_delay=1, exp_base=2, http_status_codes=[429,500,503,504])

drug_tool = SimpleOpenFDATool('drug_label_lookup','OpenFDA lookup','https://api.fda.gov/drug/label.json','{OPENFDA_API_KEY}')

drug_agent = LlmAgent(model=Gemini(model='gemini-2.5-flash-lite', retry_options=retry_config), name='drug_agent', instruction='Use the REST tool to lookup drugs', tools=[drug_tool, load_memory])

app = to_a2a(drug_agent, port=8001)
"""

nutrition_server_code = f"""
import requests
from google.adk.agents import LlmAgent
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.models.google_llm import Gemini
from google.adk.tools import BaseTool, load_memory
from google.genai import types

class SimpleFdcTool(BaseTool):
    def __init__(self, name, description, endpoint, api_key):
        super().__init__(name=name, description=description)
        self.endpoint = endpoint
        self.api_key = api_key
    async def run_async(self, *, args: dict, tool_context=None):
        body = {{'query': args.get('query'), 'api_key': '{FDC_API_KEY}'}}
        body.update({{k:v for k,v in args.items() if k != 'query'}})
        r = requests.post(self.endpoint, json=body, timeout=10)
        r.raise_for_status()
        try:
            return r.json()
        except ValueError:
            return {{'text': r.text}}

retry_config = types.HttpRetryOptions(attempts=3, initial_delay=1, exp_base=2, http_status_codes=[429,500,503,504])

food_tool = SimpleFdcTool('food_lookup','FDC lookup','https://api.nal.usda.gov/fdc/v1/foods/search','{FDC_API_KEY}')

nutrition_agent = LlmAgent(model=Gemini(model='gemini-2.5-flash-lite', retry_options=retry_config), name='nutrition_agent', instruction='Use the REST tool to lookup foods', tools=[food_tool, load_memory])

app = to_a2a(nutrition_agent, port=8000)
"""

# Write server modules
with open(os.path.join(TMP, 'drug_server.py'), 'w', encoding='utf-8') as f:
    f.write(drug_server_code)
with open(os.path.join(TMP, 'nutrition_server.py'), 'w', encoding='utf-8') as f:
    f.write(nutrition_server_code)

# Start uvicorn for both agents (if uvicorn available on PATH)
def start_uvicorn(module_name: str, port: int):
    cmd = ['uvicorn', f'{module_name}:app', '--host', '127.0.0.1', '--port', str(port)]
    return subprocess.Popen(cmd, cwd=TMP, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=os.environ.copy())

print('Starting uvicorn processes for remote agents (unless skipped)...')
if os.environ.get('SKIP_UVICORN') == '1':
    print('SKIP_UVICORN=1, skipping uvicorn startup and running agents in-process')
    drug_proc = nutrition_proc = None
else:
    try:
        drug_proc = start_uvicorn('drug_server', 8001)
        nutrition_proc = start_uvicorn('nutrition_server', 8000)
    except FileNotFoundError as e:
        print('uvicorn not found on PATH. Skipping remote servers. Run the agents in-process instead.')
        drug_proc = nutrition_proc = None

# Poll for agent-card endpoints to verify servers
def wait_for_agent(port: int, timeout: int = 30):
    url = f'http://127.0.0.1:{port}/.well-known/agent-card.json'
    for _ in range(timeout):
        try:
            r = requests.get(url, timeout=1)
            if r.status_code == 200:
                return True
        except Exception:
            time.sleep(1)
    return False

if drug_proc:
    ok = wait_for_agent(8001, timeout=15)
    print('Drug server ready:' , ok)
if nutrition_proc:
    ok2 = wait_for_agent(8000, timeout=15)
    print('Nutrition server ready:', ok2)

# Runners: run the agents in-process using Runner
drug_runner = Runner(agent=drug_agent, app_name='DrugInfoApp', session_service=session_service, memory_service=memory_service)
nutrition_runner = Runner(agent=nutrition_agent, app_name='FoodInfoApp', session_service=session_service, memory_service=memory_service)
calorie_runner = Runner(agent=calorie_agent, app_name='CalorieApp', session_service=session_service, memory_service=memory_service)

print('Runners created')


class ForwardTool(BaseTool):
    """Tool that routes a user prompt to the appropriate runner based on simple keyword heuristics."""
    def __init__(self, name: str, description: str):
        super().__init__(name=name, description=description)

    async def run_async(self, *, args: dict, tool_context: ToolContext | None = None):
        prompt = args.get('prompt') or args.get('query') or args.get('text')
        if not prompt:
            return {"error": "No prompt provided; include 'prompt' argument."}

        text = str(prompt)
        lower = text.lower()

        # Choose runner heuristics
        target_runner = None
        target_name = None
        if any(k in lower for k in ['ibuprofen', 'drug', 'medication', 'pill', 'dosage', 'side effect']):
            target_runner = drug_runner
            target_name = 'DrugInfoApp'
        elif any(k in lower for k in ['calorie', 'calories', 'percent', 'percentage', 'kcal']):
            target_runner = calorie_runner
            target_name = 'CalorieApp'
        elif any(k in lower for k in ['food', 'nutrition', 'nutrient', 'protein', 'fat', 'banana', 'apple', 'orange']):
            target_runner = nutrition_runner
            target_name = 'FoodInfoApp'
        else:
            # fallback to search agent
            target_runner = drug_runner
            target_name = 'DrugInfoApp'

        # Run the selected runner and capture the final model text
        try:
            try:
                session = await session_service.create_session(app_name=target_name, user_id='dispatcher', session_id='dispatch')
            except Exception:
                session = await session_service.get_session(app_name=target_name, user_id='dispatcher', session_id='dispatch')

            query_content = types.Content(role='user', parts=[types.Part(text=text)])
            # record the dispatched prompt for compaction monitoring
            try:
                session_histories.setdefault(session.id, [])
                session_histories[session.id].append(text)
            except Exception:
                pass
            final_text = None
            async for event in target_runner.run_async(user_id='dispatcher', session_id=session.id, new_message=query_content):
                if event.is_final_response() and event.content and event.content.parts:
                    candidate = event.content.parts[0].text
                    if candidate and candidate != 'None':
                        final_text = candidate

            return {"routed_to": target_name, "response": final_text}
        except Exception as e:
            return {"error": f"Dispatch failed: {e}"}


forward_tool = ForwardTool(name='dispatcher_forward', description='Route prompt to appropriate agent')

dispatcher_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name='dispatcher_agent',
    instruction='Route user prompts to the most appropriate agent using the dispatcher tool.',
    tools=[forward_tool, load_memory],
)

dispatcher_runner = Runner(agent=dispatcher_agent, app_name='DispatcherApp', session_service=session_service, memory_service=memory_service)

# Compaction agent and runner: summarizer used for human-in-the-loop compaction
compaction_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name='compaction_agent',
    instruction=(
        "You are a compaction assistant. Given a list of older user+assistant messages, produce a concise summary "
        "(3-6 short sentences) capturing facts, user preferences, outstanding action items, and any important values. "
        "Do NOT invent new facts. Output plain text suitable to be used as a memory summary."
    ),
    tools=[load_memory],
)

compaction_runner = Runner(agent=compaction_agent, app_name='CompactionApp', session_service=session_service, memory_service=memory_service)


async def compaction_monitor_loop(poll_interval: int = 10, history_threshold: int = 20, preserve_recent: int = 10):
    """Background coroutine: watches `session_histories` and proposes a summary when length>threshold.

    This is human-in-the-loop: it prints the proposed summary and asks for y/n approval on the console.
    If approved, it replaces older messages in `session_histories` with a single summary entry followed by recent messages.
    """
    while True:
        try:
            # snapshot keys to avoid mutation during iteration
            keys = list(session_histories.keys())
            for sid in keys:
                if sid in pending_compactions:
                    continue
                msgs = session_histories.get(sid, [])
                if len(msgs) > history_threshold:
                    # mark pending
                    pending_compactions.add(sid)
                    # prepare older messages to summarize (everything except last `preserve_recent`)
                    older = msgs[:-preserve_recent] if preserve_recent > 0 else msgs[:]
                    if not older:
                        pending_compactions.discard(sid)
                        continue

                    prompt_text = (
                        "Summarize the following conversation history. Keep it to 3-6 short sentences, "
                        "capture facts, user preferences, and outstanding action items. Do not hallucinate.\n\n"
                        + "\n\n".join(older)
                    )

                    # create a session for compaction_runner and send the summarization request
                    try:
                        # If AUTO_GENERATE_SUMMARY=1, create a simple synthetic summary without calling the LLM
                        if os.environ.get('AUTO_GENERATE_SUMMARY', '0') == '1':
                            # Simple heuristic summary: first 2 + last 2 messages
                            sample = older
                            first_part = sample[:2]
                            last_part = sample[-2:]
                            proposed = (
                                "; ".join(first_part) + " ... " + "; ".join(last_part)
                            )
                        else:
                            try:
                                sess = await session_service.create_session(app_name='CompactionApp', user_id='compactor', session_id=f'comp_{sid}')
                            except Exception:
                                sess = await session_service.get_session(app_name='CompactionApp', user_id='compactor', session_id=f'comp_{sid}')

                            query_content = types.Content(role='user', parts=[types.Part(text=prompt_text)])
                            proposed = None
                            async for ev in compaction_runner.run_async(user_id='compactor', session_id=sess.id, new_message=query_content):
                                if ev.is_final_response() and ev.content and ev.content.parts:
                                    candidate = ev.content.parts[0].text
                                    if candidate and candidate != 'None':
                                        proposed = candidate
                            if not proposed:
                                print(f"[Compaction] No summary generated for session {sid}")
                                pending_compactions.discard(sid)
                                continue

                        # Human-in-the-loop: ask for approval via console input (non-blocking)
                        print('\n[Compaction] Proposed summary for session', sid)
                        print('---')
                        print(proposed)
                        print('---')
                        # Support automated acceptance for testing via env var
                        if os.environ.get('AUTO_ACCEPT_COMPACTION', '0') == '1':
                            approved = 'y'
                            print(f"[Compaction] AUTO_ACCEPT_COMPACTION=1: auto-approving summary for session {sid}")
                        else:
                            loop = _asyncio.get_event_loop()
                            approved = await loop.run_in_executor(None, lambda: input(f"Approve summary for session {sid}? (y/n): ").strip().lower())
                        if approved == 'y':
                            # apply compaction: keep one summary entry + preserve the most recent `preserve_recent` messages
                            recent = msgs[-preserve_recent:] if preserve_recent > 0 else []
                            session_histories[sid] = [f"[SUMMARY] {proposed}"] + recent
                            print(f"[Compaction] Applied summary to session {sid}. Reduced history size to {len(session_histories[sid])}.")
                            # persist the approved summary into ADK memory_service (or fallback)
                            try:
                                ok = _persist_summary_to_memory(sid, proposed)
                                if ok:
                                    print(f"[Compaction] Summary persisted for session {sid}.")
                                else:
                                    print(f"[Compaction] Summary NOT persisted for session {sid} (fallback used).")
                            except Exception as e:
                                print(f"[Compaction] Error persisting summary for session {sid}: {e}")
                        else:
                            print(f"[Compaction] Summary rejected for session {sid}.")
                    except Exception as e:
                        print(f"[Compaction] Error during compaction for session {sid}: {e}")
                    finally:
                        pending_compactions.discard(sid)

            await _asyncio.sleep(poll_interval)
        except Exception as e:
            print(f"[Compaction] Monitor error: {e}")
            await _asyncio.sleep(poll_interval)


def start_compaction_background_thread():
    """Start a dedicated asyncio event loop in a background thread to run the compaction monitor."""
    def thread_main():
        try:
            loop = _asyncio.new_event_loop()
            _asyncio.set_event_loop(loop)
            loop.run_until_complete(compaction_monitor_loop())
        except Exception as e:
            print(f"[Compaction] Background thread exiting: {e}")

    t = threading.Thread(target=thread_main, daemon=True, name='compaction-monitor')
    t.start()

# Start compaction monitor automatically (can be disabled by env var)
if os.environ.get('DISABLE_COMPACTION_MONITOR', '0') != '1':
    start_compaction_background_thread()


def _persist_summary_to_memory(original_session_id: str, summary_text: str) -> bool:
    """Attempt to persist a summary into the ADK memory_service using likely method names.

    The ADK memory API can vary by version; try several candidate synchronous and async methods.
    If none work, fall back to writing a local JSON file `compaction_summaries.json`.
    Returns True on success, False on failure.
    """
    svc = memory_service
    tried = []
    # candidate method names and expected arg shapes
    candidates = [
        ('add_memory', ('CompactionApp', 'compactor', original_session_id, summary_text)),
        ('create_memory', ('CompactionApp', 'compactor', original_session_id, summary_text)),
        ('write_memory', ('CompactionApp', 'compactor', original_session_id, summary_text)),
        ('upsert', ('CompactionApp', 'compactor', original_session_id, summary_text)),
        ('add', ('CompactionApp', 'compactor', original_session_id, summary_text)),
        # simpler signatures
        ('add_memory', (original_session_id, summary_text)),
        ('write', (original_session_id, summary_text)),
    ]

    for name, args in candidates:
        if hasattr(svc, name):
            meth = getattr(svc, name)
            try:
                res = meth(*args)
                print(f"[Compaction] Persisted summary via {name} (sync) for session {original_session_id}")
                return True
            except Exception as e:
                tried.append((name, args, str(e)))
                continue

    # try async variants
    async_names = ['add_memory_async', 'write_memory_async', 'upsert_async', 'add_async']
    for name in async_names:
        if hasattr(svc, name):
            meth = getattr(svc, name)
            try:
                try:
                    # Prefer to use a running loop if available
                    running_loop = _asyncio.get_running_loop()
                except RuntimeError:
                    running_loop = None

                if running_loop is not None and running_loop.is_running():
                    # submit the coroutine to the running loop in a thread-safe way
                    try:
                        fut = _asyncio.run_coroutine_threadsafe(
                            meth('CompactionApp', 'compactor', original_session_id, summary_text), running_loop
                        )
                        fut.result(timeout=10)
                        print(f"[Compaction] Persisted summary via {name} (run_coroutine_threadsafe) for session {original_session_id}")
                        return True
                    except Exception as e:
                        tried.append((name, 'run_coroutine_threadsafe', str(e)))
                        continue
                else:
                    # No running loop in this thread — create a fresh loop to run the coroutine
                    new_loop = _asyncio.new_event_loop()
                    try:
                        _asyncio.set_event_loop(new_loop)
                        new_loop.run_until_complete(meth('CompactionApp', 'compactor', original_session_id, summary_text))
                        print(f"[Compaction] Persisted summary via {name} (new loop) for session {original_session_id}")
                        return True
                    except Exception as e:
                        tried.append((name, 'new_loop', str(e)))
                        continue
                    finally:
                        try:
                            new_loop.close()
                        except Exception:
                            pass
            except Exception as e:
                tried.append((name, 'async', str(e)))
                continue

    # Fallback: write to a local JSON file
    try:
        path = os.path.join(os.getcwd(), 'compaction_summaries.json')
        data = {}
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                try:
                    data = json.load(f)
                except Exception:
                    data = {}
        data[original_session_id] = {'summary': summary_text, 'timestamp': time.time()}
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        print(f"[Compaction] Persisted summary to local file {path} as fallback for session {original_session_id}")
        return True
    except Exception as e:
        print(f"[Compaction] Failed to persist summary for session {original_session_id}: {e}; tried: {tried}")
        return False

async def run_session(runner: Runner, app_name: str, user_query: str, session_id: str = 'default'):
    print(f"\n### Session: {session_id} ({app_name})")
    try:
        session = await session_service.create_session(app_name=app_name, user_id='demo_user', session_id=session_id)
    except Exception:
        session = await session_service.get_session(app_name=app_name, user_id='demo_user', session_id=session_id)

    query_content = types.Content(role='user', parts=[types.Part(text=user_query)])
    # record the user's message for compaction monitoring
    try:
        session_histories.setdefault(session.id, [])
        session_histories[session.id].append(user_query)
    except Exception:
        pass

    async for event in runner.run_async(user_id='demo_user', session_id=session.id, new_message=query_content):
        if event.is_final_response() and event.content and event.content.parts:
            text = event.content.parts[0].text
            if text and text != 'None':
                print('Model:', text)

async def main():
    await run_session(drug_runner, 'DrugInfoApp', 'Tell me about ibuprofen')
    await run_session(nutrition_runner, 'FoodInfoApp', 'Give me nutrition info for banana')
    await run_session(calorie_runner, 'CalorieApp', 'What percentage of daily calories is one banana?')

if __name__ == '__main__':
    try:
        asyncio.run(main())
    finally:
        # cleanup subprocesses
        if 'drug_proc' in globals() and drug_proc:
            drug_proc.terminate()
        if 'nutrition_proc' in globals() and nutrition_proc:
            nutrition_proc.terminate()

