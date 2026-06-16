"""
Dashboard local — Conferência TikTok / Nouê Cosméticos
Acesse em: http://localhost:5000
"""

import json
import queue
import subprocess
import sys
import threading
import uuid
import webbrowser
from pathlib import Path

from flask import Flask, Response, jsonify, render_template, request, send_file

BASE = Path(__file__).parent
app = Flask(__name__)
jobs: dict[str, dict] = {}


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _carregar_stats() -> tuple[dict, str]:
    relatorios_dir = BASE / "relatorios"
    relatorios = sorted(relatorios_dir.glob("*.html"), reverse=True) if relatorios_dir.exists() else []

    ultima_data = relatorios[0].stem if relatorios else "—"
    total_relatorios = len(relatorios)
    total_noue = 0
    total_alertas = 0
    ultimo_resumo = ""

    resumo_path = relatorios_dir / "ultimo_resumo.txt"
    if resumo_path.exists():
        ultimo_resumo = resumo_path.read_text(encoding="utf-8")
        for linha in ultimo_resumo.splitlines():
            if "vídeos nouê encontrados" in linha.lower():
                try:
                    total_noue = int(linha.split(":")[1].strip())
                except ValueError:
                    pass
            if "alertas de compliance" in linha.lower():
                try:
                    total_alertas = int(linha.split(":")[1].strip())
                except ValueError:
                    pass

    return {
        "total_relatorios": total_relatorios,
        "ultima_data": ultima_data,
        "total_noue": total_noue,
        "total_alertas": total_alertas,
    }, ultimo_resumo


def _novo_job() -> tuple[str, "queue.Queue"]:
    job_id = str(uuid.uuid4())[:8]
    q: queue.Queue = queue.Queue()
    jobs[job_id] = {"queue": q, "done": False}
    return job_id, q


def _sse_stream(job_id: str):
    q = jobs[job_id]["queue"]
    while True:
        try:
            msg = q.get(timeout=25)
            yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
            if msg.get("done"):
                break
        except queue.Empty:
            yield "data: {\"heartbeat\": true}\n\n"


# ─── Rotas ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    stats, ultimo_resumo = _carregar_stats()
    relatorios_dir = BASE / "relatorios"
    relatorios = (
        sorted([r.stem for r in relatorios_dir.glob("*.html")], reverse=True)
        if relatorios_dir.exists() else []
    )
    return render_template("index.html", stats=stats, relatorios=relatorios, ultimo_resumo=ultimo_resumo)


@app.route("/relatorio/<data>")
def ver_relatorio(data: str):
    path = BASE / "relatorios" / f"{data}.html"
    if not path.exists():
        return "Relatório não encontrado.", 404
    return send_file(str(path))


@app.route("/analisar", methods=["POST"])
def analisar():
    url = (request.json or {}).get("url", "").strip()
    if not url or "tiktok.com" not in url:
        return jsonify({"erro": "URL inválida — use uma URL do TikTok."}), 400

    job_id, q = _novo_job()

    def run():
        try:
            from conferencia import analisar_url_unico, carregar_config
            config = carregar_config()
            pasta = BASE / "videos_noue" / "manual"
            resultado = analisar_url_unico(url, config, pasta, callback=lambda m: q.put({"msg": m}))
            q.put({"done": True, "resultado": {
                "titulo": resultado.get("titulo", ""),
                "thumbnail": resultado.get("thumbnail", ""),
                "duracao": resultado.get("duracao", 0),
                "video_path": resultado.get("video_path", ""),
                "video_editado": resultado.get("video_editado", ""),
                "analise": {
                    "noue_confirmado": resultado.get("analise", {}).get("noue_confirmado", False),
                    "alertas": {
                        k: [{"inicio": s["inicio"], "fim": s["fim"], "texto": s["texto"]}
                            for s in v]
                        for k, v in resultado.get("analise", {}).get("alertas", {}).items()
                    },
                },
            }})
        except Exception as e:
            q.put({"done": True, "erro": str(e)})
        jobs[job_id]["done"] = True

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"job_id": job_id})


@app.route("/conferencia/rodar", methods=["POST"])
def rodar_conferencia():
    job_id, q = _novo_job()

    def run():
        proc = subprocess.Popen(
            [sys.executable, str(BASE / "conferencia.py")],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=str(BASE),
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                q.put({"msg": line})
        proc.wait()
        q.put({"done": True, "resultado": {"status": "concluido"}})
        jobs[job_id]["done"] = True

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"job_id": job_id})


@app.route("/progresso/<job_id>")
def progresso(job_id: str):
    if job_id not in jobs:
        return "Job não encontrado.", 404
    return Response(
        _sse_stream(job_id),
        content_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ─── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    threading.Timer(1.2, lambda: webbrowser.open("http://localhost:5000")).start()
    print("Dashboard iniciado em http://localhost:5000")
    print("Pressione Ctrl+C para encerrar.\n")
    app.run(debug=False, threaded=True, port=5000)
