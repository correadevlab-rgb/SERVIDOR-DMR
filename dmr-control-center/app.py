import asyncio
import json
import os
from collections import deque
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from services import configs, security, system
from services.configs import ConfigError
from services.paths import CONTROL_DIR, SERVICE_LOGS


app = FastAPI(title="DMR Control Center", version="1.0.0")
app.mount("/static", StaticFiles(directory=CONTROL_DIR / "static"), name="static")
templates = Jinja2Templates(directory=CONTROL_DIR / "templates")


def redirect(path: str, message: str | None = None, error: str | None = None) -> RedirectResponse:
    params = []
    if message:
        params.append("ok=" + quote(message))
    if error:
        params.append("error=" + quote(error))
    suffix = ("?" + "&".join(params)) if params else ""
    return RedirectResponse(path + suffix, status_code=303)


def current_user(request: Request) -> str | None:
    return security.verify_session(request.cookies.get("dmr_session"))


def require_user(request: Request):
    user = current_user(request)
    if not user:
        return None, redirect("/login")
    return user, None


def page(request: Request, template: str, **context):
    user, response = require_user(request)
    if response:
        return response
    base = {
        "request": request,
        "user": user,
        "ok": request.query_params.get("ok"),
        "error": request.query_params.get("error"),
        "services": system.SERVICES,
    }
    base.update(context)
    return templates.TemplateResponse(request, template, base)


@app.on_event("startup")
async def startup() -> None:
    security.ensure_admin_user()


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if current_user(request):
        return redirect("/")
    return templates.TemplateResponse(request, "login.html", {"request": request, "error": request.query_params.get("error")})


@app.post("/login")
async def login(request: Request):
    form = await request.form()
    user = security.authenticate(str(form.get("username", "")), str(form.get("password", "")))
    if not user:
        return redirect("/login", error="Usuario ou senha invalidos.")
    response = redirect("/")
    response.set_cookie(
        "dmr_session",
        security.create_session(user["username"]),
        httponly=True,
        samesite="lax",
        secure=os.environ.get("DMR_COOKIE_SECURE", "0") == "1",
    )
    return response


@app.get("/logout")
async def logout():
    response = redirect("/login")
    response.delete_cookie("dmr_session")
    return response


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return page(request, "dashboard.html", status=system.all_status(), host=system.host_metrics())


@app.post("/service/{name}/{action}")
async def service_action(request: Request, name: str, action: str):
    user, response = require_user(request)
    if response:
        return response
    ok, output = system.service_action(name, action)
    return redirect("/", message=output if ok else None, error=None if ok else output)


@app.post("/service/all/{action}")
async def all_service_action(request: Request, action: str):
    user, response = require_user(request)
    if response:
        return response
    results = system.all_action(action)
    errors = [f"{key}: {msg}" for key, ok, msg in results if not ok]
    if errors:
        return redirect("/", error=" | ".join(errors))
    return redirect("/", message=f"Acao {action} enviada para todos os servicos.")


@app.get("/hblink", response_class=HTMLResponse)
async def hblink_page(request: Request):
    try:
        data = configs.load_hblink_master()
        return page(request, "hblink.html", data=data)
    except ConfigError as exc:
        return page(request, "hblink.html", data={}, error=str(exc))


@app.post("/hblink")
async def save_hblink(request: Request):
    user, response = require_user(request)
    if response:
        return response
    form = dict(await request.form())
    try:
        if form.get("action") == "backup":
            backup = configs.manual_backup(configs.HBLINK_CFG)
            return redirect("/hblink", message=f"Backup criado: {backup.name}")
        backup = configs.save_hblink_master(form)
        return redirect("/hblink", message=f"HBLink salvo. Backup: {backup.name}")
    except Exception as exc:
        return redirect("/hblink", error=str(exc))


@app.get("/bridges", response_class=HTMLResponse)
async def bridges_page(request: Request):
    try:
        routes = configs.load_rules()
    except Exception:
        routes = []
    return page(request, "bridges.html", routes=routes, emergency=configs.emergency_routes())


@app.post("/bridges")
async def save_bridges(request: Request):
    user, response = require_user(request)
    if response:
        return response
    form = dict(await request.form())
    try:
        if form.get("action") == "backup":
            backup = configs.manual_backup(configs.RULES_PY)
            return redirect("/bridges", message=f"Backup criado: {backup.name}")
        routes = json.loads(str(form.get("routes_json", "[]")))
        if form.get("action") == "emergency":
            routes.extend(configs.emergency_routes())
        if form.get("action") == "preview":
            source = configs.generate_rules_source(routes)
            return page(request, "bridges.html", routes=configs.normalize_routes(routes), preview=source, emergency=configs.emergency_routes())
        backup = configs.save_rules(routes)
        if form.get("action") == "apply":
            ok, output = system.service_action("hblink", "restart")
            if not ok:
                return redirect("/bridges", error=f"rules.py salvo, mas HBLink nao reiniciou: {output}")
            return redirect("/bridges", message=f"rules.py salvo e HBLink reiniciado. Backup: {backup.name}")
        return redirect("/bridges", message=f"rules.py salvo. Backup: {backup.name}")
    except Exception as exc:
        return redirect("/bridges", error=str(exc))


@app.get("/ipsc", response_class=HTMLResponse)
async def ipsc_page(request: Request):
    try:
        data = configs.load_ipsc()
        return page(request, "ipsc.html", data=data)
    except Exception as exc:
        return page(request, "ipsc.html", data={}, error=str(exc))


@app.post("/ipsc")
async def save_ipsc(request: Request):
    user, response = require_user(request)
    if response:
        return response
    form = dict(await request.form())
    try:
        if form.get("action") == "backup":
            backup = configs.manual_backup(configs.IPSC_TOML)
            return redirect("/ipsc", message=f"Backup criado: {backup.name}")
        backup = configs.save_ipsc(form)
        if form.get("action") == "apply":
            system.service_action("ipsc2hbp", "restart")
        return redirect("/ipsc", message=f"IPSC2HBP salvo. Backup: {backup.name}")
    except Exception as exc:
        return redirect("/ipsc", error=str(exc))


@app.get("/hytera", response_class=HTMLResponse)
async def hytera_page(request: Request):
    try:
        data = configs.load_hytera()
        return page(request, "hytera.html", data=data)
    except Exception as exc:
        return page(request, "hytera.html", data=None, error=str(exc))


@app.post("/hytera")
async def save_hytera(request: Request):
    user, response = require_user(request)
    if response:
        return response
    form = dict(await request.form())
    try:
        if form.get("action") == "backup":
            backup = configs.manual_backup(configs.HYTERA_INI)
            return redirect("/hytera", message=f"Backup criado: {backup.name}")
        backup = configs.save_hytera(form)
        if form.get("action") == "apply":
            system.service_action("hytera", "restart")
        return redirect("/hytera", message=f"Hytera salvo. Backup: {backup.name}")
    except Exception as exc:
        return redirect("/hytera", error=str(exc))


@app.get("/topology", response_class=HTMLResponse)
async def topology(request: Request):
    return page(request, "topology.html", status=system.all_status())


@app.get("/logs", response_class=HTMLResponse)
async def logs_page(request: Request):
    return page(request, "logs.html", log_files=SERVICE_LOGS, log_recording=system.log_recording_enabled())


@app.post("/logs/recording/{action}")
async def log_recording(request: Request, action: str):
    user, response = require_user(request)
    if response:
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    if action not in {"start", "stop"}:
        return JSONResponse({"ok": False, "error": "Acao invalida."}, status_code=400)
    enabled = action == "start"
    system.set_log_recording(enabled)
    results = system.all_action("restart")
    errors = [f"{key}: {msg}" for key, ok, msg in results if not ok]
    if errors:
        return JSONResponse({"ok": False, "error": " | ".join(errors)}, status_code=500)
    return {"ok": True, "enabled": enabled}


@app.post("/logs/{service}/clear")
async def clear_log(request: Request, service: str):
    user, response = require_user(request)
    if response:
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    path = SERVICE_LOGS.get(service)
    if not path:
        return JSONResponse({"ok": False, "error": "Servico de log desconhecido."}, status_code=404)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return {"ok": True, "service": service}


@app.get("/backups", response_class=HTMLResponse)
async def backups_page(request: Request):
    return page(request, "backups.html", backups=configs.list_backups())


@app.post("/backups/restore")
async def restore_backup(request: Request):
    user, response = require_user(request)
    if response:
        return response
    form = await request.form()
    try:
        target = configs.restore_backup(str(form.get("name", "")))
        return redirect("/backups", message=f"Backup restaurado em {target.name}.")
    except Exception as exc:
        return redirect("/backups", error=str(exc))


@app.get("/users", response_class=HTMLResponse)
async def users_page(request: Request):
    users = security.load_users()
    return page(request, "users.html", users=users.get("users", []))


@app.post("/users/password")
async def change_password(request: Request):
    user, response = require_user(request)
    if response:
        return response
    form = await request.form()
    password = str(form.get("password", ""))
    confirm = str(form.get("confirm", ""))
    if password != confirm:
        return redirect("/users", error="As senhas nao conferem.")
    try:
        security.update_admin_password(password)
        return redirect("/users", message="Senha do admin atualizada.")
    except Exception as exc:
        return redirect("/users", error=str(exc))


async def webptt_snapshot() -> dict:
    result = {"health": {}, "talkgroups": [], "status": {}}
    async with httpx.AsyncClient(timeout=2.0, verify=False) as client:
        for key, url in {
            "health": "http://127.0.0.1:8080/health",
            "talkgroups": "http://127.0.0.1:8080/api/talkgroups",
            "status": "http://127.0.0.1:8080/api/status",
        }.items():
            try:
                response = await client.get(url)
                if response.status_code == 200:
                    result[key] = response.json()
            except Exception:
                pass
    return result


@app.get("/webptt-admin", response_class=HTMLResponse)
async def webptt_admin(request: Request):
    snapshot = await webptt_snapshot()
    return page(request, "webptt_admin.html", snapshot=snapshot, routes=configs.load_rules())


@app.get("/api/status")
async def api_status(request: Request):
    user, response = require_user(request)
    if response:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return {"services": system.all_status(), "host": system.host_metrics()}


@app.websocket("/ws/status")
async def ws_status(websocket: WebSocket):
    await websocket.accept()
    try:
        async for payload in system.status_stream():
            await websocket.send_json(payload)
    except WebSocketDisconnect:
        return


@app.websocket("/ws/logs/{service}")
async def ws_logs(websocket: WebSocket, service: str):
    await websocket.accept()
    path = SERVICE_LOGS.get(service)
    if not path:
        await websocket.send_text("Servico de log desconhecido.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    def visible(line: str) -> bool:
        return service != "webptt" or "WEBPTT" in line
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            history = deque(fh, maxlen=220)
            for line in history:
                if visible(line):
                    await websocket.send_text(line.rstrip())
            fh.seek(0, os.SEEK_END)
            while True:
                line = fh.readline()
                if line:
                    if visible(line):
                        await websocket.send_text(line.rstrip())
                else:
                    try:
                        if path.stat().st_size < fh.tell():
                            fh.seek(0, os.SEEK_SET)
                    except OSError:
                        pass
                    await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        return
    except Exception as exc:
        await websocket.send_text(f"Erro ao ler log: {exc}")


@app.get("/health")
async def health():
    return {"ok": True, "app": "DMR Control Center"}
