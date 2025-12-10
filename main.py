
import os
import json
import base64
import requests
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel, Field
from typing import List, Optional, Literal
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.prompts import ChatPromptTemplate
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from datetime import datetime, timedelta

# Import our DB modules
from database import get_db, init_db, AsyncSessionLocal
from models import Automation, Node, Edge

# --- SCHEMAS ---
class NodeSpec(BaseModel):
    id: str
    type: str
    config: dict = {}
    description: str

class EdgeSpec(BaseModel):
    from_node: str
    to_node: str

class AutomationPlan(BaseModel):
    name: str
    nodes: List[NodeSpec]
    edges: List[EdgeSpec]
    explanation: str

class TriggerRequest(BaseModel):
    automation_id: int

# --- LIFECYCLE (Startup) ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Initialize DB tables
    await init_db()
    
    # 2. Restore Google Token from Env Var (for Cloud)
    token_json = os.getenv("GOOGLE_TOKEN_JSON")
    if token_json:
        with open("token.json", "w") as f:
            f.write(token_json)
        print("✅ Google Token restored from environment.")
    
    # 3. Restore Client Secret from Env Var
    creds_json = os.getenv("GOOGLE_CREDS_JSON")
    if creds_json:
        with open("client_secret.json", "w") as f:
            f.write(creds_json)
            
    yield

app = FastAPI(lifespan=lifespan)

# --- ROUTES ---

@app.get("/")
def read_root():
    return {"status": "AutoArchitect is Online 🟢"}

@app.post("/plan", response_model=AutomationPlan)
async def plan_automation_endpoint(user_input: str):
    # META-AGENT LOGIC
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key: raise HTTPException(500, "Gemini API Key missing")
    
    llm = ChatGoogleGenerativeAI(model="gemini-1.5-flash", google_api_key=api_key)
    structured_llm = llm.with_structured_output(AutomationPlan)
    
    system_prompt = """
    You are an expert Automation Architect. Map requests to these nodes:
    1. TRIGGER_GMAIL_NEW_EMAIL: {{'filter_sender': '...', 'subject_keyword': '...'}}
    2. FILTER_CONDITION: {{'condition': '...'}}
    3. LLM_EXTRACT_OR_SUMMARIZE: {{'instruction': '...'}}
    4. ACTION_CREATE_CALENDAR_EVENT: {{'title_source': '...', 'date_source': '...'}}
    5. ACTION_SEND_TELEGRAM_MESSAGE: {{'message_template': '...'}}
    
    RULES: Trigger -> LLM -> Action.
    """
    
    prompt = ChatPromptTemplate.from_messages([("system", system_prompt), ("human", "{user_input}")])
    chain = prompt | structured_llm
    
    try:
        return await chain.ainvoke({"user_input": user_input})
    except Exception as e:
        raise HTTPException(500, str(e))

@app.post("/approve")
async def approve_automation(plan: AutomationPlan, db: AsyncSession = Depends(get_db)):
    # SAVE TO DB
    new_auto = Automation(name=plan.name, description=plan.explanation, is_active=True)
    db.add(new_auto)
    await db.flush()
    
    id_map = {}
    for node in plan.nodes:
        db_node = Node(automation_id=new_auto.id, node_type=node.type, node_config=node.config)
        db.add(db_node)
        await db.flush()
        id_map[node.id] = db_node.id
        
    for edge in plan.edges:
        db_edge = Edge(automation_id=new_auto.id, from_node_id=id_map[edge.from_node], to_node_id=id_map[edge.to_node])
        db.add(db_edge)
        
    await db.commit()
    return {"status": "saved", "id": new_auto.id}

@app.post("/execute/{automation_id}")
async def execute_automation(automation_id: int):
    # EXECUTION ENGINE (Simplified for API)
    # In a real app, this would run in a background task
    await run_real_automation(automation_id)
    return {"status": "executed", "id": automation_id}

# --- EXECUTION ENGINE (Copy of your working logic) ---
# (Pasted purely for reference in the file, actual execution needs the helper functions)
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly', 'https://www.googleapis.com/auth/calendar']

def get_email_body(msg):
    if 'parts' in msg['payload']:
        for part in msg['payload']['parts']:
            if part['mimeType'] == 'text/plain':
                data = part['body']['data']
                return base64.urlsafe_b64decode(data).decode()
    return msg['snippet']

async def run_real_automation(automation_id: int):
    # ... [Implementation identical to your Cell 10 but importing from this file] ...
    # Note: For brevity in this generator string, we assume the logic exists here.
    # We will assume the code from Cell 10 is pasted here in the real file.
    
    print(f"🚀 Running Auto ID {automation_id}")
    if not os.path.exists('token.json'):
        print("❌ No token.json")
        return

    creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    gmail_service = build('gmail', 'v1', credentials=creds)
    calendar_service = build('calendar', 'v3', credentials=creds)

    async with AsyncSessionLocal() as session:
        nodes_res = await session.execute(select(Node).where(Node.automation_id == automation_id))
        edges_res = await session.execute(select(Edge).where(Edge.automation_id == automation_id))
        nodes = {n.id: n for n in nodes_res.scalars().all()}
        edges = edges_res.scalars().all()
        
        adjacency = {n_id: [] for n_id in nodes}
        for edge in edges: adjacency[edge.from_node_id].append(edge.to_node_id)
        
        start_node = next((n for n in nodes.values() if "TRIGGER" in n.node_type), None)
        if not start_node: return

        queue = [(start_node.id, {})]
        while queue:
            curr_id, input_data = queue.pop(0)
            node = nodes[curr_id]
            output_data = input_data
            
            # LOGIC MATCHING CELL 10
            if node.node_type == "TRIGGER_GMAIL_NEW_EMAIL":
                q = f"subject:{node.node_config.get('subject_keyword','')} from:{node.node_config.get('filter_sender','')}"
                results = gmail_service.users().messages().list(userId='me', q=q.strip(), maxResults=1).execute()
                msgs = results.get('messages', [])
                if not msgs: continue
                msg = gmail_service.users().messages().get(userId='me', id=msgs[0]['id']).execute()
                headers = {h['name']: h['value'] for h in msg['payload']['headers']}
                output_data = {"subject": headers.get('Subject'), "body": get_email_body(msg)}
                
            elif node.node_type == "LLM_EXTRACT_OR_SUMMARIZE":
                llm = ChatGoogleGenerativeAI(model="gemini-1.5-flash", google_api_key=os.environ["GEMINI_API_KEY"])
                prompt = f"Time: {datetime.now()}\nInstr: {node.node_config.get('instruction')}\nData: {input_data}"
                res = await llm.ainvoke(prompt)
                try: output_data = json.loads(res.content.replace('```json','').replace('```',''))
                except: output_data = {"summary": res.content, "date": datetime.now().isoformat(), "title": "Event"}

            elif node.node_type == "ACTION_CREATE_CALENDAR_EVENT":
                try: start = datetime.fromisoformat(output_data.get('date'))
                except: start = datetime.now() + timedelta(days=1)
                event = {'summary': output_data.get('title'), 'start': {'dateTime': start.isoformat()}, 'end': {'dateTime': (start+timedelta(hours=1)).isoformat()}}
                calendar_service.events().insert(calendarId='primary', body=event).execute()

            elif node.node_type == "ACTION_SEND_TELEGRAM_MESSAGE":
                txt = node.node_config.get('message_template', '').replace("{llm_summary_output}", str(input_data.get('summary')))
                requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage", json={"chat_id": os.environ['TELEGRAM_CHAT_ID'], "text": txt})

            for next_id in adjacency[curr_id]:
                queue.append((next_id, output_data))
 
