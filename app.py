"""Flet push-to-talk desktop assistant."""

from __future__ import annotations

import asyncio
import threading
import time

import flet as ft
import numpy as np
import sounddevice as sd

from ia_service import IAService

SAMPLE_RATE = 16_000
MAX_RECORDING_SECONDS = 300


def main(page: ft.Page) -> None:
    page.title = "Asistente de escritorio"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = ft.Colors.BLUE_GREY_900
    page.padding = 24
    page.window_min_width = 620
    page.window_min_height = 650

    service: IAService | None = None
    service_error: str | None = None
    recording = False
    recording_stop: threading.Event | None = None
    recording_chunks: list[np.ndarray] = []
    try:
        service = IAService()
        status_text = "Listo. Pulsa «Grabar voz» para empezar."
    except RuntimeError as exc:
        service_error = str(exc)
        status_text = service_error

    status = ft.Text(status_text, color=ft.Colors.BLUE_GREY_200, size=13)
    response_text = ft.Text("", selectable=True)
    prompt = ft.TextField(
        label="Escribe una orden",
        hint_text="Ej.: crea una carpeta en el escritorio y abre VS Code",
        expand=True,
        on_submit=None,
    )
    allow_critical = ft.Switch(
        label="Permitir acciones críticas (apagado programado/reinicio requieren confirmación)",
        value=False,
    )
    log_list = ft.ListView(expand=True, spacing=6, auto_scroll=True)
    send_button = ft.Button("Enviar")
    mic_button = ft.Button("Grabar voz")

    def add_log(message: str) -> None:
        log_list.controls.append(ft.Text(message, size=12, selectable=True))
        page.update()

    async def confirm_critical(title: str, details: str) -> bool:
        if not allow_critical.value:
            add_log("Bloqueada: habilita el interruptor para solicitar confirmación.")
            return False

        loop = asyncio.get_running_loop()
        decision: asyncio.Future[bool] = loop.create_future()
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=ft.Text(details, selectable=True),
            actions=[
                ft.TextButton(
                    "Cancelar",
                    on_click=lambda _: finish_confirmation(False),
                ),
                ft.TextButton(
                    "Confirmar",
                    on_click=lambda _: finish_confirmation(True),
                ),
            ],
        )

        def finish_confirmation(approved: bool) -> None:
            if not decision.done():
                decision.set_result(approved)
            page.pop_dialog()

        page.show_dialog(dialog)
        return await decision

    async def run_instruction(text: str) -> None:
        nonlocal service
        if service is None:
            status.value = service_error or "Configura GROQ_API_KEY en el archivo .env."
            page.update()
            return
        if not text.strip():
            status.value = "Escribe o dicta una instrucción."
            page.update()
            return

        send_button.disabled = True
        mic_button.disabled = True
        prompt.disabled = True
        status.value = "Procesando instrucción..."
        response_text.value = ""
        prompt.value = ""
        page.update()
        try:
            response_text.value = await service.handle_text(
                text, add_log, confirm_critical
            )
            status.value = "Listo."
        except Exception as exc:
            status.value = f"Error: {exc}"
            prompt.value = text
            add_log(f"Error: {exc}")
        finally:
            send_button.disabled = False
            mic_button.disabled = False
            prompt.disabled = False
            page.update()

    async def send_clicked(_: ft.ControlEvent) -> None:
        await run_instruction(prompt.value or "")

    async def audio_ready(audio: np.ndarray) -> None:
        nonlocal service
        if audio.size == 0:
            status.value = "No se capturó audio. Inténtalo de nuevo."
            mic_button.disabled = False
            send_button.disabled = False
            prompt.disabled = False
            page.update()
            return
        if service is None:
            status.value = service_error or "Configura GROQ_API_KEY en .env."
            mic_button.disabled = False
            send_button.disabled = False
            prompt.disabled = False
            page.update()
            return
        status.value = "Transcribiendo audio..."
        page.update()
        try:
            transcript = await service.transcribe_audio(audio, SAMPLE_RATE)
            prompt.value = transcript
            page.update()
            await run_instruction(transcript)
        except Exception as exc:
            status.value = f"Error de audio: {exc}"
            add_log(f"Error de audio: {exc}")
            mic_button.disabled = False
            send_button.disabled = False
            prompt.disabled = False
            page.update()

    async def mic_clicked(_: ft.ControlEvent) -> None:
        nonlocal recording, recording_stop, recording_chunks
        if service is None:
            status.value = service_error or "Configura GROQ_API_KEY en .env."
            page.update()
            return

        loop = asyncio.get_running_loop()
        if recording:
            if recording_stop is not None:
                recording_stop.set()
            mic_button.content = "Deteniendo..."
            mic_button.disabled = True
            status.value = "Deteniendo grabación..."
            page.update()
            return

        recording = True
        recording_chunks = []
        stop_event = threading.Event()
        recording_stop = stop_event
        mic_button.content = "Detener grabación"
        send_button.disabled = True
        prompt.disabled = True
        status.value = "Grabando... pulsa «Detener grabación» cuando quieras."
        page.update()

        def capture_audio() -> None:
            try:
                def collect_audio(
                    audio_chunk: np.ndarray,
                    *_: object,
                ) -> None:
                    recording_chunks.append(audio_chunk.copy())

                started_at = time.monotonic()
                with sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    callback=collect_audio,
                ):
                    while not stop_event.wait(0.1):
                        if time.monotonic() - started_at >= MAX_RECORDING_SECONDS:
                            break
                audio = (
                    np.concatenate(recording_chunks, axis=0).reshape(-1)
                    if recording_chunks
                    else np.empty(0, dtype=np.int16)
                )

                def finish_capture(captured_audio: np.ndarray = audio) -> None:
                    nonlocal recording, recording_stop
                    recording = False
                    recording_stop = None
                    mic_button.content = "Grabar voz"
                    mic_button.disabled = True
                    status.value = "Transcribiendo audio..."
                    page.update()
                    asyncio.create_task(audio_ready(captured_audio))

                loop.call_soon_threadsafe(finish_capture)
            except Exception as exc:
                def report_error(error: Exception = exc) -> None:
                    nonlocal recording, recording_stop
                    recording = False
                    recording_stop = None
                    mic_button.content = "Grabar voz"
                    status.value = f"Error de micrófono: {error}"
                    mic_button.disabled = False
                    send_button.disabled = False
                    prompt.disabled = False
                    add_log(f"Error de micrófono: {error}")
                    page.update()

                loop.call_soon_threadsafe(report_error)

        threading.Thread(
            target=capture_audio,
            name="microphone-capture",
            daemon=True,
        ).start()

    send_button.on_click = send_clicked
    mic_button.on_click = mic_clicked

    page.add(
        ft.Column(
            [
                ft.Text("Asistente de escritorio", size=26, weight=ft.FontWeight.BOLD),
                ft.Text(
                    "Control por voz y texto · detén la grabación cuando quieras",
                    color=ft.Colors.BLUE_GREY_300,
                ),
                ft.Container(
                    content=ft.Row(
                        [prompt, send_button, mic_button],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    padding=ft.Padding.only(top=16, bottom=8),
                ),
                allow_critical,
                status,
                ft.Text("Respuesta", weight=ft.FontWeight.BOLD),
                ft.Container(
                    content=response_text,
                    padding=12,
                    bgcolor=ft.Colors.BLUE_GREY_900,
                    border_radius=8,
                    width=float("inf"),
                ),
                ft.Text("Registro de acciones", weight=ft.FontWeight.BOLD),
                ft.Container(
                    content=log_list,
                    expand=True,
                    padding=12,
                    bgcolor=ft.Colors.BLUE_GREY_900,
                    border_radius=8,
                ),
            ],
            expand=True,
            spacing=12,
        )
    )


ft.run(main)
