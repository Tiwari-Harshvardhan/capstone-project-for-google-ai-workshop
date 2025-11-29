import os
import asyncio
from config import GOOGLE_API_KEY
from openFDAapi import api
from fooddataCentralapi import food_api
try:
    os.environ["GOOGLE_API_KEY"] = GOOGLE_API_KEY
    os.environ["api"] = api
    os.environ["food_api"] = food_api
    print("Setup and authentication complete.")
except Exception as e:
    print(
    f"Authentication Error: Please make sure you have added 'GOOGLE_API_KEY' to your Kaggle secrets. Details: {e}"
    )
# Core imports required for the script
from google.genai import types
drug_agent_code = '''
import os
import requests
from google.adk.agents import LlmAgent
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.models.google_llm import Gemini
from google.genai import types
from google.adk.tools import BaseTool, load_memory

retry_config = types.HttpRetryOptions(
    attempts=5,
    initial_delay=1,
    exp_base=2,
    http_status_codes=[429, 500, 503, 504],
)


class SimpleOpenFDATool(BaseTool):
    def __init__(self, name, description, endpoint, headers=None):
        super().__init__(name=name, description=description)
        self.endpoint = endpoint
        self._headers = headers or {"Content-Type": "application/json"}

    async def run_async(self, *, args: dict, tool_context=None):
        params = {k: v for k, v in args.items() if v is not None}
        resp = requests.get(self.endpoint, params=params, headers=self._headers, timeout=10)
        resp.raise_for_status()
        try:
            return resp.json()
        except ValueError:
            return {"text": resp.text}


drug_tool = SimpleOpenFDATool(
    name="drug_label_lookup",
    description="OpenFDA drug label lookup",
    endpoint="https://api.fda.gov/drug/label.json",
)

drug_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="drug_agent",
    instruction="Use the MCP Tool to provide the information for the requested drug",
    tools=[drug_tool, load_memory],
)

app = to_a2a(drug_agent, port=8001)
'''
                        ]
                    },
                    "intermediate_data": {
                        "tool_uses": [
                            {
                                "name": "drug_label_lookup",
                               
                            }
                        ]
                    },
                }
            ],
        },
    ],
}

nutrition_agent_code = '''
import os
import requests
from google.adk.agents import LlmAgent
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.models.google_llm import Gemini
from google.genai import types
from google.adk.tools import BaseTool, load_memory

retry_config = types.HttpRetryOptions(
        attempts=5,
        initial_delay=1,
        exp_base=2,
        http_status_codes=[429, 500, 503, 504],
)


class SimpleFdcTool(BaseTool):
        def __init__(self, name, description, endpoint, headers=None):
                super().__init__(name=name, description=description)
                self.endpoint = endpoint
                self._headers = headers or {"Content-Type": "application/json"}

        async def run_async(self, *, args: dict, tool_context=None):
                body = {k: v for k, v in args.items() if v is not None}
                resp = requests.post(self.endpoint, json=body, headers=self._headers, timeout=10)
                resp.raise_for_status()
                try:
                        return resp.json()
                except ValueError:
                        return {"text": resp.text}


food_tool = SimpleFdcTool(
        name="food_lookup",
        description="FoodData Central search",
        endpoint="https://api.nal.usda.gov/fdc/v1/foods/search",
)

nutrition_agent = LlmAgent(
        model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
        name="nutrition_agent",
        instruction="Use the MCP Tool to provide the nutritional information for the requested food",
        tools=[food_tool, load_memory],
)

app = to_a2a(nutrition_agent, port=8000)
'''


#create evaluation configuration with basic criteria

eval_config = {
    "criteria": {
        "tool_trajectory_avg_score": 1.0,  # Perfect tool usage required
        "response_match_score": 0.8,  # 80% text similarity threshold
    }
}

os.makedirs("food_lookup", exist_ok=True)
with open("food_lookup/test_config.json", "w") as f:
    json.dump(eval_config, f, indent=2)







test_cases = {
    "eval_set_id": "food_lookup_integration_suite",
    "eval_cases": [
        {
            "eval_id": "detail about banana",
            "conversation": [
                {
                    "user_content": {
                        "parts": [
                            {"text": "Please provide nutritional information about banana."}
                        ]
                    },
                    "final_response": {
                        "parts": [
                            {
                                "text": "Bananas are rich in potassium, vitamin C, and dietary "
                            }
                        ]
                    },
                    "intermediate_data": {
                        "tool_uses": [
                            {
                                "name": "food_lookup",
                                
                            }
                        ]
                    },
                }
            ],
        },
        {
            "eval_id": "detail about almonds",
            "conversation": [
                {
                    "user_content": {
                        "parts": [{"text": "Please provide nutritional information about almonds."}]
                    },
                    "final_response": {
                        "parts": [
                            {
                                "text": "Almonds are a good source of healthy fats, protein, "
                            }
                        ]
                    },
                    "intermediate_data": {
                        "tool_uses": [
                            {
                                "name": "food_lookup",
                               
                            }
                        ]
                    },
                }
            ],
        },
    ],
}


import json

with open("food_lookup/integration.evalset.json", "w") as f:
    json.dump(test_cases, f, indent=2)

print("Evaluation test cases created")
print("\nTest scenarios:")
for case in test_cases["eval_cases"]:
    user_msg = case["conversation"][0]["user_content"]["parts"][0]["text"]
    print(f"{case['eval_id']}: {user_msg}")

print("\nExpected results:")
print("basic_device_control: Should pass both criteria")
print(
    "wrong_tool_usage_test: May fail tool_trajectory if agent uses wrong parameters"
)
print(
    "poor_response_quality_test: May fail response_match if response differs too much"
)

# The following ADK eval command is for interactive/Jupyter use and is
# commented out for script execution. To run manually, execute in a shell:
# adk eval food_lookup food_lookup/integration.evalset.json --config_file_path=food_lookup/test_config.json --print_detailed_results








#wrap tools
os.makedirs("drug_label_lookup", exist_ok=True)
os.makedirs("food_lookup", exist_ok=True)

# Simple BaseTool wrappers so agents can call REST APIs directly.
class OpenFDATool(BaseTool):
    def __init__(self, name: str, description: str, endpoint: str, headers: dict | None = None):
        super().__init__(name=name, description=description)
        self.endpoint = endpoint
        self._headers = headers or {}

    async def run_async(self, *, args: dict, tool_context: ToolContext):
        # Map expected argument names to query params; keep it flexible
        params = {k: v for k, v in args.items() if v is not None}
        try:
            resp = requests.get(self.endpoint, params=params, headers=self._headers, timeout=10)
            resp.raise_for_status()
            try:
                return resp.json()
            except ValueError:
                return {"text": resp.text}
        except Exception as e:
            return {"error": str(e)}


class FdcTool(BaseTool):
    def __init__(self, name: str, description: str, endpoint: str, headers: dict | None = None):
        super().__init__(name=name, description=description)
        self.endpoint = endpoint
        self._headers = headers or {"Content-Type": "application/json"}

    async def run_async(self, *, args: dict, tool_context: ToolContext):
        # For FDC, requests expect JSON body with query and api_key
        body = {k: v for k, v in args.items() if v is not None}
        try:
            resp = requests.post(self.endpoint, json=body, headers=self._headers, timeout=10)
            resp.raise_for_status()
            try:
                return resp.json()
            except ValueError:
                return {"text": resp.text}
        except Exception as e:
            return {"error": str(e)}


drug_tool = OpenFDATool(
    name="drug_label_lookup",
    description="Search OpenFDA for drug label information",
    endpoint="https://api.fda.gov/drug/label.json",
    headers={"Content-Type": "application/json"},
)

food_tool = FdcTool(
    name="food_lookup",
    description="Search FoodData Central for nutrition information",
    endpoint="https://api.nal.usda.gov/fdc/v1/foods/search",
    headers={"Content-Type": "application/json"},
)

# Shared services
memory_service = InMemoryMemoryService()
session_service = InMemorySessionService()


#agents

# Create drug agent with MCP integration
APP_NAME = "DrugInfoApp"
USER_ID = "demo_user"

drug_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="drug_agent",
    instruction="Use the MCP Tool to provide the information for the requested drug",
    tools=[drug_tool, load_memory],  # agent now has a REST tool and memory
)
drug_a2a_app = to_a2a(
    drug_agent, port=8001  # Port where this agent will be served
)





# First, let's save the drug agent to a file that uvicorn can import
drug_agent_code = '''
import os
from google.adk.agents import LlmAgent
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.models.google_llm import Gemini
from google.genai import types

retry_config = types.HttpRetryOptions(
    attempts=5,  # Maximum retry attempts
    exp_base=7,  # Delay multiplier
    initial_delay=1,
    http_status_codes=[429, 500, 503, 504],  # Retry on these HTTP errors
)



drug_label_lookup = {
    "name": "drug_label_lookup",
    "description": "Searches OpenFDA for drug label information...",
    "input_schema": {
        "type": "object",
        "properties": {
            "search_term": {
                "type": "string",
                "description": "The drug name or active ingredient to search for."
            }
        },
        "required": ["search_term"]
    },
    "output_schema": {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "brand_name": {"type": "string"},
                        "generic_name": {"type": "string"},
                        "purpose": {"type": "array", "items": {"type": "string"}},
                        "warnings": {"type": "array", "items": {"type": "string"}}
                    }
                }
            }
        }
    },
    "endpoint": "https://api.fda.gov/drug/label.json",
    "method": "GET",
    "query_parameters": {
        "search": "openfda.brand_name:${search_term}",
        "limit": "1",
        "api_key": "${api}"
    },
    "headers": {
        "Content-Type": "application/json"
    }
}



APP_NAME = "DrugInfoApp"
USER_ID = "demo_user"

drug_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="drug_agent",
    instruction="Use the MCP Tool to provide the information for the requested drug",
    tools=[drug_label_lookup, load_memory],#agent now has access to memory and can access it whenever it need to
)
drug_a2a_app = to_a2a(
    drug_agent, port=8001  # Port where this agent will be served
)


 

# Create the A2A app
app = to_a2a(drug_agent, port=8001)
'''

# Start uvicorn server in background
# Note: We write the agent file to the platform tempdir and start uvicorn
drug_server_path = os.path.join(tempfile.gettempdir(), "drug_server.py")
with open(drug_server_path, "w") as f:
    f.write(drug_agent_code)

drug_server_process = subprocess.Popen(
    [
        "uvicorn",
        "drug_server:app",  # Module:app format
        "--host",
        "localhost",
        "--port",
        "8001",
    ],
    cwd=tempfile.gettempdir(),  # Use platform temp directory
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    env={**os.environ},  # Pass environment variables (including GOOGLE_API_KEY)
)


# Wait for server to start (poll until it responds)
max_attempts = 30
for attempt in range(max_attempts):
    try:
        response = requests.get(
            "http://localhost:8001/.well-known/agent-card.json", timeout=1
        )
        if response.status_code == 200:
            print(f"\n drug Agent server is running!")
            print(f"   Server URL: http://localhost:8001")
            print(f"   Agent card: http://localhost:8001/.well-known/agent-card.json")
            break
    except requests.exceptions.RequestException:
        time.sleep(5)
        print(".", end="", flush=True)
else:
    print("\n Server may not be ready yet. Check manually if needed.")

# Store the process so we can stop it later
globals()["drug_server_process"] = drug_server_process




remote_drug_agent = RemoteA2aAgent(
    name="drug_agent",
    description="Agent that provides drug information using OpenFDA",
    # Point to the agent card URL - this is where the A2A protocol metadata lives
    agent_card=f"http://localhost:8001{AGENT_CARD_WELL_KNOWN_PATH}",
)






# Create nutrition agent with MCP integration
APP_NAME = "FoodInfoApp"
USER_ID = "demo_user"

nutrition_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="nutrition_agent",
    instruction="Use the MCP Tool to provide the nutritional information for the requested food",
    tools=[food_tool, load_memory],  # agent now has a REST tool and memory
)
nutrition_a2a_app = to_a2a(
    nutrition_agent, port=8000  # Port where this agent will be served
)










# First, let's save the product catalog agent to a file that uvicorn can import
nutrition_agent_code = '''
import os
from google.adk.agents import LlmAgent
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.models.google_llm import Gemini
from google.genai import types

retry_config = types.HttpRetryOptions(
    attempts=5,  # Maximum retry attempts
    exp_base=7,  # Delay multiplier
    initial_delay=1,
    http_status_codes=[429, 500, 503, 504],  # Retry on these HTTP errors
)




food_lookup = {
  "name": "food_lookup",
  "description": "Searches FoodData Central for nutrition information based on food name or keyword.",
  "input_schema": {
    "type": "object",
    "properties": {
      "query": {
        "type": "string",
        "description": "Food name or keyword to search for (e.g., 'banana', 'almonds')."
      }
    },
    "required": ["query"]
  },
  "output_schema": {
    "type": "object",
    "properties": {
      "foods": {
        "type": "array",
        "items": {
          "type": "object",
          "properties": {
            "description": { "type": "string" },
            "dataType": { "type": "string" },
            "foodCategory": { "type": "string" },
            "nutrients": {
              "type": "array",
              "items": {
                "type": "object",
                "properties": {
                  "name": { "type": "string" },
                  "amount": { "type": "number" },
                  "unitName": { "type": "string" }
                }
              }
            }
          }
        }
      }
    }
  },
  "endpoint": "https://api.nal.usda.gov/fdc/v1/foods/search",
  "method": "POST",
  "headers": {
    "Content-Type": "application/json"
  },
  "body_parameters": {
    "query": "${query}",
    "api_key": "${food_api}"
  }
}


APP_NAME = "FoodInfoApp"
USER_ID = "demo_user"

nutrition_agent = LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="nutrition_agent",
    instruction="Use the MCP Tool to provide the nutritional information for the requested food",
    tools=[food_lookup, load_memory],  #agent now has access to memory and can search it whenever it decides to
)
nutrition_a2a_app = to_a2a(
    nutrition_agent, port=8000  # Port where this agent will be served
)




# Create the A2A app
app = to_a2a(nutrition_agent, port=8000)
'''

nutrition_server_path = os.path.join(tempfile.gettempdir(), "nutrition_server.py")
with open(nutrition_server_path, "w") as f:
    f.write(nutrition_agent_code)

# Start uvicorn server in background
# Note: We redirect output to avoid cluttering the notebook
nutrition_server_process = subprocess.Popen(
    [
        "uvicorn",
        "nutrition_server:app",  # Module:app format
        "--host",
        "localhost",
        "--port",
        "8000",
    ],
    cwd=tempfile.gettempdir(),  # Use platform temp directory
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    env={**os.environ},  # Pass environment variables (including GOOGLE_API_KEY)
)


# Wait for server to start (poll until it responds)
max_attempts = 30
for attempt in range(max_attempts):
    try:
        response = requests.get(
            "http://localhost:8000/.well-known/agent-card.json", timeout=1
        )
        if response.status_code == 200:
            print(f"\n✅ Product Catalog Agent server is running!")
            print(f"   Server URL: http://localhost:8000")
            print(f"   Agent card: http://localhost:8000/.well-known/agent-card.json")
            break
    except requests.exceptions.RequestException:
        time.sleep(5)
        print(".", end="", flush=True)
else:
    print("\n Server may not be ready yet. Check manually if needed.")

# Store the process so we can stop it later
globals()["nutrition_server_process"] = nutrition_server_process




remote_nutrition_agent = RemoteA2aAgent(
    name="nutrition_agent",
    description="Agent that provides nutritional information using FoodData Central",
    # Point to the agent card URL - this is where the A2A protocol metadata lives
    agent_card=f"http://localhost:8000{AGENT_CARD_WELL_KNOWN_PATH}",
)






#create a general agent which will distribute the tasks to either drug or nutrition agent based on user query
general_agent =  LlmAgent(
    model=Gemini(model="gemini-2.5-flash-lite", retry_options=retry_config),
    name="general_agent",
    instruction="Based on the user query, decide whether to use the drug_agent or nutrition_agent to provide the best answer. If the query is about drugs or medications, use drug_agent. If it's about food or nutrition, use nutrition_agent.",
    tools=[remote_drug_agent, remote_nutrition_agent],

)




# Runners with memory support

# drug runner
drug_runner = Runner(
    agent = drug_agent,
    app_name = "DrugInfoApp",
    session_service=session_service,
    memory_service=memory_service,
)


# nutrition runner
nutrition_runner = Runner(
        agent = nutrition_agent,
        app_name = "FoodInfoApp",
        session_service=session_service,
        memory_service=memory_service,
)

print("Agent and Runner created with memory support")




async def run_session(
    runner_instance: Runner, user_queries: list[str] | str, session_id: str = "default"
):
    """Helper function to run queries in a session and display responses."""
    print(f"\n### Session: {session_id}")

    # Create or retrieve session
    try:
        session = await session_service.create_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=session_id
        )
    except:
        session = await session_service.get_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=session_id
        )

    # Convert single query to list
    if isinstance(user_queries, str):
        user_queries = [user_queries]

    # Process each query
    for query in user_queries:
        print(f"\nUser > {query}")
        query_content = types.Content(role="user", parts=[types.Part(text=query)])

        # Stream agent response
        async for event in runner_instance.run_async(
            user_id=USER_ID, session_id=session.id, new_message=query_content
        ):
            if event.is_final_response() and event.content and event.content.parts:
                text = event.content.parts[0].text
                if text and text != "None":
                    print(f"Model: > {text}")



# Run both agents
async def main():
    await run_session(drug_runner, "Tell me about ibuprofen", app_name="DrugInfoApp")
    await run_session(nutrition_runner, "Give me nutrition info for banana", app_name="FoodInfoApp")

asyncio.run(main())










