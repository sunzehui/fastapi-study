from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api import admin, api, assistants, chat, knowledge, session
from app.agents import api as agents_api
from app.core.database import init_db
from app.agents.pantry import api as pantry

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(lifespan=lifespan)

app.include_router(chat.router)
app.include_router(session.router)
app.include_router(pantry.router)
app.include_router(admin.router)
app.include_router(assistants.router)
app.include_router(agents_api.router)
app.include_router(knowledge.router)
app.include_router(api.router)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

templates = Jinja2Templates(directory=BASE_DIR / "templates")


@app.get("/")
def index(request: Request):
    return templates.TemplateResponse(request, "assistants_page.html")


@app.get("/assistants")
def assistants_page(request: Request):
    return templates.TemplateResponse(request, "assistants_page.html")


@app.get("/chat/{agent}")
def chat_page(request: Request, agent: str):
    return templates.TemplateResponse(request, "index.html", {"agent": agent})


@app.get("/admin/assistants")
def admin_assistants_page(request: Request):
    return templates.TemplateResponse(request, "assistants.html")


@app.get("/admin")
def admin_page(request: Request):
    return templates.TemplateResponse(request, "admin.html")


@app.get("/knowledge")
def knowledge_page(request: Request):
    return templates.TemplateResponse(request, "knowledge.html")


@app.get("/knowledge/new")
def knowledge_new_page(request: Request):
    return templates.TemplateResponse(request, "knowledge_new.html")


@app.get("/knowledge/base/{name}")
def knowledge_base_page(request: Request, name: str):
    return templates.TemplateResponse(
        request, "knowledge_base.html", {"base": name}
    )
