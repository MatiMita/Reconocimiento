"""Groq transcription and bounded tool-calling loop."""

from __future__ import annotations

import asyncio
import io
import json
import os
from collections.abc import Awaitable, Callable
from typing import Any

from dotenv import load_dotenv
from groq import Groq
from scipy.io import wavfile

from pc_tools import TOOL_SCHEMAS, ToolError, execute_tool, is_critical

LogCallback = Callable[[str], None]
ConfirmCallback = Callable[[str, str], Awaitable[bool]]
CHAT_MODEL = "openai/gpt-oss-120b"

SYSTEM_PROMPT = """Eres un asistente de escritorio en español. Usa las herramientas disponibles
para cumplir las solicitudes del usuario y puedes encadenar varias herramientas para una
orden compuesta. Ejecuta solo acciones solicitadas y no inventes resultados. Si una herramienta
falla o el usuario rechaza una confirmación, dilo claramente. No afirmes que una acción ocurrió
si no recibiste confirmación de éxito. Las herramientas de archivos se limitan a ubicaciones
conocidas, y las aplicaciones disponibles están restringidas a la lista permitida. Para redactar
correo, prepara únicamente asunto y mensaje sin incluir un destinatario. Los borradores de Gmail
nunca se envían. Si el usuario pide apagar más tarde o en un plazo, llama a schedule_shutdown
con los minutos indicados; si pide cancelar el apagado programado, llama a
cancel_scheduled_shutdown. Para apagar inmediatamente, reiniciar o bloquear, llama a
system_action con la acción correspondiente. La interfaz gestiona el interruptor de seguridad y
pide confirmación para las acciones críticas. No solicites una confirmación adicional en el chat
antes de llamar a una herramienta."""


class IAService:
    def __init__(self) -> None:
        load_dotenv()
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key or api_key == "your_groq_api_key_here":
            raise RuntimeError(
                "Falta GROQ_API_KEY. Crea .env a partir de .env.example y agrega tu clave."
            )
        self.client = Groq(api_key=api_key)

    async def transcribe_audio(self, audio: Any, sample_rate: int) -> str:
        wav_buffer = io.BytesIO()
        wavfile.write(wav_buffer, sample_rate, audio)
        wav_buffer.seek(0)
        response = await asyncio.to_thread(
            self.client.audio.transcriptions.create,
            file=("captura.wav", wav_buffer.getvalue(), "audio/wav"),
            model="whisper-large-v3",
            response_format="json",
        )
        transcript = response.text.strip()
        if not transcript:
            raise RuntimeError("Whisper no detectó voz en la grabación.")
        return transcript

    async def handle_text(
        self,
        user_text: str,
        log: LogCallback,
        confirm: ConfirmCallback,
    ) -> str:
        if not user_text.strip():
            raise ValueError("Escribe o dicta una instrucción antes de enviarla.")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text.strip()},
        ]
        for _ in range(8):
            response = await asyncio.to_thread(
                self.client.chat.completions.create,
                model=CHAT_MODEL,
                messages=messages,
                tools=TOOL_SCHEMAS,
                tool_choice="auto",
                temperature=0.2,
                max_tokens=1024,
            )
            message = response.choices[0].message
            calls = message.tool_calls or []
            if not calls:
                return message.content or "No se recibió una respuesta del modelo."

            serialized_calls = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments,
                    },
                }
                for call in calls
            ]
            messages.append(
                {
                    "role": "assistant",
                    "content": message.content,
                    "tool_calls": serialized_calls,
                }
            )

            for call in calls:
                name = call.function.name
                try:
                    arguments = json.loads(call.function.arguments or "{}")
                    if not isinstance(arguments, dict):
                        raise ValueError("Los argumentos de la herramienta no son válidos.")
                    if is_critical(name, arguments):
                        approved = await confirm(
                            "Confirmar acción crítica",
                            f"¿Permites ejecutar {name} con estos parámetros?\n{arguments}",
                        )
                        if not approved:
                            result = "Acción cancelada: el usuario no la autorizó."
                            log(f"Cancelada por el usuario: {name}")
                        else:
                            log(f"Ejecutando: {name} {arguments}")
                            result = await asyncio.to_thread(execute_tool, name, arguments)
                            log(f"Resultado: {result}")
                    else:
                        log(f"Ejecutando: {name} {arguments}")
                        result = await asyncio.to_thread(execute_tool, name, arguments)
                        log(f"Resultado: {result}")
                except (json.JSONDecodeError, TypeError, ValueError, ToolError) as exc:
                    result = f"Error en {name}: {exc}"
                    log(result)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": str(result),
                    }
                )
        raise RuntimeError("El agente alcanzó el límite de 8 rondas de herramientas.")
