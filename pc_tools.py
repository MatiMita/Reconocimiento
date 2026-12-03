"""Restricted Windows tools exposed to the Groq function-calling agent."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
import pyautogui
import pyperclip
import screen_brightness_control as sbc


class ToolError(Exception):
    """Raised when a requested desktop action cannot safely be completed."""


APP_ALIASES: dict[str, tuple[str, ...]] = {
    "notepad": ("notepad.exe",),
    "bloc de notas": ("notepad.exe",),
    "calculadora": ("calc.exe",),
    "calculator": ("calc.exe",),
    "explorador": ("explorer.exe",),
    "explorer": ("explorer.exe",),
    "vscode": ("code.exe",),
    "visual studio code": ("code.exe",),
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
}

PROCESS_ALIASES: dict[str, tuple[str, ...]] = {
    "notepad": ("notepad.exe",),
    "bloc de notas": ("notepad.exe",),
    "calculadora": ("calculatorapp.exe", "calc.exe"),
    "calculator": ("calculatorapp.exe", "calc.exe"),
    "explorador": ("explorer.exe",),
    "explorer": ("explorer.exe",),
    "vscode": ("code.exe",),
    "visual studio code": ("code.exe",),
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Abre una aplicación de la lista permitida.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "enum": sorted(APP_ALIASES),
                        "description": "Aplicación que se quiere abrir.",
                    }
                },
                "required": ["app"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_app",
            "description": "Cierra una aplicación permitida; requiere confirmación del usuario.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "enum": sorted(PROCESS_ALIASES),
                        "description": "Aplicación que se quiere cerrar.",
                    }
                },
                "required": ["app"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_web",
            "description": "Abre una URL HTTP(S) o busca en Google o YouTube.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "URL o texto para buscar.",
                    },
                    "provider": {
                        "type": "string",
                        "enum": ["url", "google", "youtube"],
                    },
                },
                "required": ["target", "provider"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_gmail",
            "description": (
                "Abre Gmail con un borrador sin destinatario y con el asunto y mensaje indicados. "
                "Nunca envía el correo."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {
                        "type": "string",
                        "maxLength": 998,
                        "minLength": 1,
                        "description": "Asunto del borrador.",
                    },
                    "body": {
                        "type": "string",
                        "maxLength": 4000,
                        "minLength": 1,
                        "description": "Mensaje del borrador.",
                    },
                },
                "required": ["subject", "body"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_action",
            "description": (
                "Controla multimedia, volumen, brillo, captura, estadísticas, "
                "bloqueo, apagado o reinicio. Las acciones críticas requieren confirmación."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "volume_up",
                            "volume_down",
                            "mute",
                            "play_pause",
                            "next_track",
                            "previous_track",
                            "set_brightness",
                            "screenshot",
                            "system_stats",
                            "lock",
                            "shutdown",
                            "restart",
                        ],
                    },
                    "brightness": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 100,
                        "description": "Porcentaje, obligatorio para set_brightness.",
                    },
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_shutdown",
            "description": (
                "Programa el apagado de Windows después del número de minutos indicado. "
                "Es una acción crítica que requiere confirmación."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "minutes": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 1440,
                        "description": "Minutos hasta apagar; entre 1 y 1440.",
                    }
                },
                "required": ["minutes"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_scheduled_shutdown",
            "description": (
                "Cancela un apagado de Windows que ya esté programado. "
                "No requiere confirmación."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_folder",
            "description": "Crea una carpeta en Escritorio, Descargas o Documentos.",
            "parameters": {
                "type": "object",
                "properties": {
                    "folder_name": {
                        "type": "string",
                        "description": "Nombre simple de la carpeta, sin rutas.",
                    },
                    "location": {
                        "type": "string",
                        "enum": ["desktop", "downloads", "documents"],
                    },
                },
                "required": ["folder_name", "location"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "organize_by_extension",
            "description": (
                "Mueve archivos de Descargas a subcarpetas por extensión; "
                "requiere confirmación del usuario."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Busca archivos por nombre en ubicaciones conocidas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Texto del nombre."},
                    "location": {
                        "type": "string",
                        "enum": ["desktop", "downloads", "documents"],
                    },
                },
                "required": ["query", "location"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Escribe texto en la ventana que actualmente tiene el foco.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "maxLength": 2000,
                        "description": "Texto que se debe escribir.",
                    }
                },
                "required": ["text"],
                "additionalProperties": False,
            },
        },
    },
]

TOOL_NAMES = {schema["function"]["name"] for schema in TOOL_SCHEMAS}


def _known_folder(location: str) -> Path:
    folder_names = {
        "desktop": "Desktop",
        "downloads": "Downloads",
        "documents": "Documents",
    }
    folder_name = folder_names.get(location)
    if folder_name is None:
        raise ToolError("Ubicación no permitida.")
    candidates = [Path.home() / folder_name]
    onedrive = os.getenv("OneDrive")
    if onedrive:
        candidates.append(Path(onedrive) / folder_name)
    return next((path for path in candidates if path.is_dir()), candidates[0])


def open_app(app: str) -> str:
    key = app.strip().casefold()
    executables = APP_ALIASES.get(key)
    if not executables:
        raise ToolError("Aplicación no permitida. Usa un nombre de la lista.")

    candidate_paths: dict[str, tuple[Path, ...]] = {
        "chrome.exe": (
            Path(os.environ.get("ProgramFiles", "C:\\Program Files"))
            / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"))
            / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Google" / "Chrome" / "Application" / "chrome.exe",
        ),
        "msedge.exe": (
            Path(os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"))
            / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("ProgramFiles", "C:\\Program Files"))
            / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        ),
        "firefox.exe": (
            Path(os.environ.get("ProgramFiles", "C:\\Program Files"))
            / "Mozilla Firefox" / "firefox.exe",
            Path(os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"))
            / "Mozilla Firefox" / "firefox.exe",
        ),
    }
    for executable in executables:
        resolved = shutil.which(executable)
        if resolved:
            subprocess.Popen([resolved])
            return f"Aplicación abierta: {app}."
        for candidate in candidate_paths.get(executable, ()):
            if candidate.is_file():
                subprocess.Popen([str(candidate)])
                return f"Aplicación abierta: {app}."

    if key in {"vscode", "visual studio code"}:
        candidates = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"
            / "Microsoft VS Code" / "Code.exe",
            Path(os.environ.get("ProgramFiles", "C:\\Program Files"))
            / "Microsoft VS Code" / "Code.exe",
        ]
        for candidate in candidates:
            if candidate.is_file():
                subprocess.Popen([str(candidate)])
                return f"Aplicación abierta: {app}."

    raise ToolError(f"No se encontró una instalación de {app}.")


def close_app(app: str) -> str:
    names = PROCESS_ALIASES.get(app.strip().casefold())
    if not names:
        raise ToolError("Aplicación no permitida. Usa un nombre de la lista.")

    matches: list[psutil.Process] = []
    for process in psutil.process_iter(["name"]):
        try:
            if (process.info.get("name") or "").casefold() in names:
                matches.append(process)
        except psutil.Error:
            continue

    if not matches:
        return f"No se encontraron procesos abiertos de {app}."
    for process in matches:
        try:
            process.terminate()
        except psutil.Error as exc:
            raise ToolError(f"No se pudo cerrar {app}: {exc}") from exc
    _, alive = psutil.wait_procs(matches, timeout=3)
    if alive:
        raise ToolError(
            f"{len(alive)} proceso(s) de {app} no respondieron al cierre."
        )
    return f"Aplicación cerrada: {app}."


def open_web(target: str, provider: str) -> str:
    if not target.strip():
        raise ToolError("El destino no puede estar vacío.")
    if provider == "url":
        parsed = urllib.parse.urlparse(target)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ToolError("Solo se permiten URLs completas HTTP o HTTPS.")
        url = target
    elif provider == "google":
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(target)
    elif provider == "youtube":
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(
            target
        )
    else:
        raise ToolError("Proveedor de búsqueda no permitido.")
    if not webbrowser.open(url):
        raise ToolError("Windows no pudo abrir el navegador predeterminado.")
    return f"Abierto en el navegador: {url}"


def draft_gmail(subject: str, body: str) -> str:
    fields = {
        "subject": (subject, 998, ""),
        "body": (body, 4000, "\r\n\t"),
    }
    for name, (value, limit, allowed_controls) in fields.items():
        if not isinstance(value, str):
            raise ToolError(f"El campo {name} debe ser texto.")
        if len(value) > limit:
            raise ToolError(f"El campo {name} supera el máximo de {limit} caracteres.")
        if any(
            ord(character) < 32 and character not in allowed_controls
            for character in value
        ):
            raise ToolError(f"El campo {name} contiene caracteres de control no permitidos.")
        if not value.strip():
            raise ToolError(f"El campo {name} no puede estar vacío.")

    query = {"view": "cm", "fs": "1"}
    query["su"] = subject
    query["body"] = body
    url = "https://mail.google.com/mail/?" + urllib.parse.urlencode(query)
    if not webbrowser.open(url):
        raise ToolError("Windows no pudo abrir Gmail en el navegador predeterminado.")
    return "Se abrió Gmail con el asunto y el mensaje, sin destinatario; no se envió."


def _media_key(virtual_key: int) -> None:
    if os.name != "nt":
        raise ToolError("El control multimedia está disponible solo en Windows.")
    user32 = ctypes.windll.user32
    user32.keybd_event(virtual_key, 0, 0, 0)
    user32.keybd_event(virtual_key, 0, 2, 0)


def system_action(action: str, brightness: int | None = None) -> str:
    media_keys = {
        "volume_up": (0xAF, "Volumen aumentado."),
        "volume_down": (0xAE, "Volumen reducido."),
        "mute": (0xAD, "Silencio alternado."),
        "play_pause": (0xB3, "Reproducción pausada o reanudada."),
        "next_track": (0xB0, "Siguiente pista."),
        "previous_track": (0xB1, "Pista anterior."),
    }
    if action in media_keys:
        key, message = media_keys[action]
        _media_key(key)
        return message
    if action == "set_brightness":
        if brightness is None or not 0 <= brightness <= 100:
            raise ToolError("Indica un brillo entre 0 y 100.")
        sbc.set_brightness(brightness)
        return f"Brillo ajustado a {brightness}%."
    if action == "screenshot":
        directory = Path.home() / "Pictures" / "Screenshots"
        directory.mkdir(parents=True, exist_ok=True)
        filename = directory / f"captura_{datetime.now():%Y%m%d_%H%M%S}.png"
        pyautogui.screenshot().save(filename)
        return f"Captura guardada en: {filename}"
    if action == "system_stats":
        cpu = psutil.cpu_percent(interval=0.4)
        memory = psutil.virtual_memory()
        return (
            f"CPU: {cpu:.1f}%; RAM: {memory.percent:.1f}% "
            f"({memory.used // (1024 ** 3)} / {memory.total // (1024 ** 3)} GB)."
        )
    if action in {"lock", "shutdown", "restart"}:
        if os.name != "nt":
            raise ToolError("Esta acción solo está disponible en Windows.")
        if action == "lock":
            if not ctypes.windll.user32.LockWorkStation():
                raise ToolError("Windows no pudo bloquear la sesión.")
            return "Sesión bloqueada."
        option = "/s" if action == "shutdown" else "/r"
        subprocess.Popen(
            ["shutdown", option, "/t", "0"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return "Apagado iniciado." if action == "shutdown" else "Reinicio iniciado."
    raise ToolError("Acción del sistema desconocida.")


def schedule_shutdown(minutes: int) -> str:
    if os.name != "nt":
        raise ToolError("El apagado programado está disponible solo en Windows.")
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 1440:
        raise ToolError("El plazo debe ser de 1 a 1440 minutos.")

    seconds = minutes * 60
    try:
        subprocess.run(
            ["shutdown", "/s", "/t", str(seconds)],
            check=True,
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise ToolError(f"Windows no pudo programar el apagado: {detail}") from exc
    return f"Apagado programado en {minutes} minuto(s). Puedes decir «cancela el apagado» para anularlo."


def cancel_scheduled_shutdown() -> str:
    if os.name != "nt":
        raise ToolError("La cancelación está disponible solo en Windows.")
    try:
        subprocess.run(
            ["shutdown", "/a"],
            check=True,
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise ToolError(f"No se pudo cancelar el apagado programado: {detail}") from exc
    return "Apagado programado cancelado."


def create_folder(folder_name: str, location: str) -> str:
    name = folder_name.strip()
    if (
        not name
        or name in {".", ".."}
        or any(character in name for character in '<>:"/\\|?*')
        or name.endswith((".", " "))
    ):
        raise ToolError("Usa un nombre de carpeta válido, sin rutas.")
    destination = _known_folder(location) / name
    try:
        destination.mkdir(parents=False, exist_ok=False)
    except FileExistsError as exc:
        raise ToolError(f"La carpeta ya existe: {destination}") from exc
    return f"Carpeta creada: {destination}"


def organize_by_extension() -> str:
    downloads = _known_folder("downloads")
    if not downloads.is_dir():
        raise ToolError(f"No existe la carpeta Descargas: {downloads}")

    moved = 0
    for source in downloads.iterdir():
        if not source.is_file():
            continue
        extension = source.suffix.lower().lstrip(".") or "sin_extension"
        folder = downloads / extension
        folder.mkdir(exist_ok=True)
        destination = folder / source.name
        if destination.exists():
            timestamp = int(time.time() * 1000)
            destination = folder / f"{source.stem}_{timestamp}{source.suffix}"
        shutil.move(str(source), str(destination))
        moved += 1
    return f"Se organizaron {moved} archivo(s) de Descargas por extensión."


def search_files(query: str, location: str) -> str:
    needle = query.strip().casefold()
    if not needle:
        raise ToolError("El texto de búsqueda no puede estar vacío.")
    root = _known_folder(location)
    if not root.is_dir():
        raise ToolError(f"No existe la ubicación: {root}")

    found: list[str] = []
    scanned = 0
    max_scanned = 20_000
    max_results = 50
    for current, directories, filenames in os.walk(root, followlinks=False):
        directories[:] = [
            name for name in directories if not name.startswith(".")
        ]
        for filename in filenames:
            scanned += 1
            if needle in filename.casefold():
                found.append(str(Path(current) / filename))
                if len(found) >= max_results:
                    break
            if scanned >= max_scanned:
                break
        if len(found) >= max_results or scanned >= max_scanned:
            break
    if not found:
        suffix = " (búsqueda limitada a 20 000 archivos)" if scanned >= max_scanned else ""
        return f"No se encontraron coincidencias{suffix}."
    result = "\n".join(found)
    if scanned >= max_scanned:
        result += "\n(Búsqueda limitada a 20 000 archivos.)"
    elif len(found) == max_results:
        result += "\n(Resultados limitados a 50.)"
    return result


def type_text(text: str) -> str:
    if len(text) > 2000:
        raise ToolError("El texto supera el máximo de 2000 caracteres.")
    if not text:
        return "No había texto para escribir."
    if text.isascii():
        pyautogui.write(text, interval=0.01)
    else:
        previous_clipboard = pyperclip.paste()
        pyperclip.copy(text)
        try:
            pyautogui.hotkey("ctrl", "v")
        finally:
            pyperclip.copy(previous_clipboard)
    return f"Texto escrito ({len(text)} caracteres) en la ventana activa."


TOOL_FUNCTIONS = {
    "open_app": open_app,
    "close_app": close_app,
    "open_web": open_web,
    "draft_gmail": draft_gmail,
    "system_action": system_action,
    "schedule_shutdown": schedule_shutdown,
    "cancel_scheduled_shutdown": cancel_scheduled_shutdown,
    "create_folder": create_folder,
    "organize_by_extension": organize_by_extension,
    "search_files": search_files,
    "type_text": type_text,
}

CRITICAL_TOOLS = {"close_app", "organize_by_extension", "schedule_shutdown"}
CRITICAL_SYSTEM_ACTIONS = {"lock", "shutdown", "restart"}


def is_critical(tool_name: str, arguments: dict[str, Any]) -> bool:
    return tool_name in CRITICAL_TOOLS or (
        tool_name == "system_action"
        and arguments.get("action") in CRITICAL_SYSTEM_ACTIONS
    )


def execute_tool(tool_name: str, arguments: dict[str, Any]) -> str:
    function = TOOL_FUNCTIONS.get(tool_name)
    if function is None:
        raise ToolError(f"Herramienta desconocida: {tool_name}")
    try:
        return function(**arguments)
    except ToolError:
        raise
    except (
        OSError,
        psutil.Error,
        pyautogui.PyAutoGUIException,
        ValueError,
        RuntimeError,
    ) as exc:
        raise ToolError(f"No se pudo completar {tool_name}: {exc}") from exc
