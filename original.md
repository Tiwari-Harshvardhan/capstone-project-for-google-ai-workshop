import os
import asyncio
from config import GOOGLE_API_KEY
from openFDAapi import api
from fooddataCentralAPI import food_api

try:
    os.environ["GOOGLE_API_KEY"] = GOOGLE_API_KEY
    os.environ["api"] = api
    os.environ["food_api"]=food_api
    print("Setup and authentication complete.")
except Exception as e:
    print(
        f"Authentication Error: Please make sure you have added 'GOOGLE_API_KEY' to your Kaggle secrets. Details: {e}"
    )


import json
import requests
import subprocess
import time
import uuid

from google.adk.agents import LlmAgent
from google.adk.agents.remote_a2a_agent import (
    RemoteA2aAgent,
    AGENT_CARD_WELL_KNOWN_PATH,
)

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.models.google_llm import Gemini
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

# Hide additional warnings in the notebook
import warnings

warnings.filterwarnings("ignore")
from typing import Any, Dict
from google.adk.agents import Agent, LlmAgent
from google.adk.apps.app import App, EventsCompactionConfig
from google.adk.sessions import DatabaseSessionService
from google.adk.sessions import InMemorySessionService
from google.adk.tools.tool_context import ToolContext
from google.adk.tools import Tool
import uuid
from google.genai import types
from google.adk.models.google_llm import Gemini
from google.adk.runners import Runner
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters
from google.adk.apps.app import App, ResumabilityConfig
from google.adk.tools.function_tool import FunctionTool
from google.adk.memory import InMemoryMemoryService
from google.adk.tools import load_memory, preload_memory

print("ADK components imported successfully.")


# Retry configuration for robust API
retry_config = {
    "max_retries": 3,
    "initial_delay": 1,  # in seconds
    "backoff_factor": 2,
    "retry_on_status": [500, 502, 503, 504],
}


# Define Drug Label Lookup Tool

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




# Create evaluation configuration with basic criteria

eval_config = {
    "criteria": {
        "tool_trajectory_avg_score": 1.0,  # Perfect tool usage required
        "response_match_score": 0.8,  # 80% text similarity threshold
    }
}

with open("drug_label_lookup/test_config.json", "w") as f:
    json.dump(eval_config, f, indent=2)





# Create evaluation test cases that reveal tool usage and response quality problems

test_cases = {
    "eval_set_id": "drug_label_lookup_integration_suite",
    "eval_cases": [
        {
            "eval_id": "detail about ibuprofen",
            "conversation": [
                {
                    "user_content": {
                        "parts": [
                            {"text": "Please provide details about ibuprofen."}
                        ]
                    },
                    "final_response": {
                        "parts": [
                            {
                                "text": "Ibuprofen is a nonsteroidal anti-inflammatory drug "
                            }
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
        {
            "eval_id": "detail about aspirin",
            "conversation": [
                {
                    "user_content": {
                        "parts": [{"text": "Please provide details about aspirin."}]
                    },
                    "final_response": {
                        "parts": [
                            {
                                "text": "Aspirin is used to reduce fever and relieve mild to moderate "
                            }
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



import json

with open("drug_label_lookup/integration.evalset.json", "w") as f:
    json.dump(test_cases, f, indent=2)

print("Evaluation test cases created")
print("\nTest scenarios:")
for case in test_cases["eval_cases"]:
    user_msg = case["conversation"][0]["user_content"]["parts"][0]["text"]
    print(f"• {case['eval_id']}: {user_msg}")

print("\nExpected results:")
print("basic_device_control: Should pass both criteria")
print(
    "wrong_tool_usage_test: May fail tool_trajectory if agent uses wrong parameters"
)
print(
    "poor_response_quality_test: May fail response_match if response differs too much"
)

#run this command to execute evaluation
!adk eval drug_label_lookup drug_label_lookup/integration.evalset.json --config_file_path=drug_label_lookup/test_config.json --print_detailed_results







# Define Food Lookup Tool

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




#create evaluation configuration with basic criteria

eval_config = {
    "criteria": {
        "tool_trajectory_avg_score": 1.0,  # Perfect tool usage required
        "response_match_score": 0.8,  # 80% text similarity threshold
    }
}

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

#run this command to execute evaluation
!adk eval food_lookup food_lookup/integration.evalset.json --config_file_path=food_lookup/test_config.json --print_detailed_results




def show_python_code_and_result(response):
    for i in range(len(response)):
        # Check if the response contains a valid function call result from the code executor
        if (
            (response[i].content.parts)
            and (response[i].content.parts[0])
            and (response[i].content.parts[0].function_response)
            and (response[i].content.parts[0].function_response.response)
        ):
            response_code = response[i].content.parts[0].function_response.response
            if "result" in response_code and response_code["result"] != "```":
                if "tool_code" in response_code["result"]:
                    print(
                        "Generated Python Code >> ",
                        response_code["result"].replace("tool_code", ""),
                    )
                else:
                    print("Generated Python Response >> ", response_code["result"])


print("✅ Helper functions defined.")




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






#wrap tools
drug_tool = Tool.from_dict(drug_label_lookup)
food_tool = Tool.from_dict(food_lookup)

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
    tools=[drug_label_lookup, load_memory],#agent now has access to memory and can access it whenever it need to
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

# Write the product catalog agent to a temporary file
with open("/tmp/drug_server.py", "w") as f:
    f.write(drug_agent_code)


# Start uvicorn server in background
# Note: We redirect output to avoid cluttering the notebook
server_process = subprocess.Popen(
    [
        "uvicorn",
        "drug_server:app",  # Module:app format
        "--host",
        "localhost",
        "--port",
        "8001",
    ],
    cwd="/tmp",  # Run from /tmp where the file is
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
globals()["drug_server_process"] = server_process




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
    tools=[food_lookup, load_memory],  #agent now has access to memory and can search it whenever it decides to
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

# Write the product catalog agent to a temporary file
with open("/tmp/nutrition_server.py", "w") as f:
    f.write(nutrition_agent_code)


# Start uvicorn server in background
# Note: We redirect output to avoid cluttering the notebook
server_process = subprocess.Popen(
    [
        "uvicorn",
        "nutrition_server:app",  # Module:app format
        "--host",
        "localhost",
        "--port",
        "8000",
    ],
    cwd="/tmp",  # Run from /tmp where the file is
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
globals()["nutrition_server_process"] = server_process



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




#Runners with memory support

#drug runner
from google.adk.runners import InMemoryRunner
runner = Runner(
  agent = drug_agent,
  app_name = "DrugInfoApp",
  session_service=session_service,
  memory_service=memory_service,  #memory service is now available
  
)


#nutrition runner
runner = Runner(
    agent = nutrition_agent,
    app_name = "FoodInfoApp",
    session_service=session_service,
    memory_service=memory_service,  #memory service is now available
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
