Agent Chat UI

This workspace provides a simple agents demo and a minimal web UI that lets you chat with a dispatcher. The dispatcher routes user prompts to the appropriate agent (drug, nutrition, calorie) and returns the agent's response.

Quick start (recommended in a virtualenv):

- Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

- Run the main agents (this creates the agents/runners in-process):

```powershell
python "c:\capstone project\main_new.py"
```

- Start the web UI (in a separate terminal):

```powershell
python "c:\capstone project\web_ui.py"
```

- Open http://127.0.0.1:8501 in your browser and try messages like:
  - "How many calories in a banana?"
  - "Tell me about ibuprofen"
  - "What's the nutrition for apple"

Notes:
- The web UI uses the `dispatcher_runner` created by `main_new.py`. Importing `main_new.py` constructs the agents/runners in-process.
- If your environment lacks a FoodData Central API key or the API returns 403, the calorie lookups will fail — consider setting `FDC_API_KEY` in `fooddataCentralapi.py` or via environment variables.
- To skip spawning uvicorn servers from `main_new.py` set `SKIP_UVICORN=1` before running it.
