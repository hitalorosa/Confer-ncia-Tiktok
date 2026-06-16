"""
Conferência Semanal — @pinkrecomenda / Nouê Cosméticos
Roda toda segunda-feira e audita os vídeos dos últimos 7 dias.
"""

import io
import json
import os
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).parent
CONFIG_PATH = BASE / "config.json"


def carregar_config() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def normalizar(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()


def contem_alguma(texto: str, palavras: list[str]) -> list[str]:
    texto_n = normalizar(texto)
    encontradas = []
    for p in palavras:
        if normalizar(p) in texto_n:
            encontradas.append(p)
    return encontradas


# ─── 1. Listar vídeos do perfil (últimos N dias) ─────────────────────────────

def listar_videos(config: dict) -> list[dict]:
    perfil = config["perfil"]
    dias = config["dias_retroativos"]
    data_limite = (datetime.now() - timedelta(days=dias)).strftime("%Y%m%d")

    print(f"\n[1/7] Buscando vídeos de {perfil} desde {data_limite}...")

    # Perfil público — sem cookies (cookies do Chrome ficam bloqueados quando o browser está aberto)
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--flat-playlist",
        "--dump-json",
        "--dateafter", data_limite,
        "--no-warnings",
        perfil,
    ]

    resultado = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")

    if resultado.returncode != 0 and not resultado.stdout.strip():
        print(f"  [ERRO] yt-dlp falhou ao listar vídeos:\n{resultado.stderr[-600:]}")
        return []

    # Filtro de data no lado Python (reforça o --dateafter do yt-dlp)
    data_limite_dt = datetime.now() - timedelta(days=dias)

    videos = []
    for linha in resultado.stdout.strip().split("\n"):
        linha = linha.strip()
        if not linha:
            continue
        try:
            dados = json.loads(linha)
            upload_date = dados.get("upload_date", "")
            if upload_date:
                try:
                    d = datetime.strptime(upload_date, "%Y%m%d")
                    if d < data_limite_dt:
                        continue  # Vídeo fora do período, ignora
                except ValueError:
                    pass
            videos.append({
                "id": dados.get("id", ""),
                "url": dados.get("url") or dados.get("webpage_url") or f"https://www.tiktok.com/@pinkrecomenda/video/{dados.get('id','')}",
                "titulo": dados.get("title", ""),
                "descricao": dados.get("description", "") or "",
                "data": dados.get("upload_date", ""),
                "thumbnail": dados.get("thumbnail", ""),
                "duracao": dados.get("duration", 0),
            })
        except json.JSONDecodeError:
            pass

    print(f"  {len(videos)} vídeo(s) encontrado(s) no período.")
    return videos


# ─── 2. Pré-filtro de Nouê (título + descrição) ──────────────────────────────

def prefiltrar_noue(videos: list[dict], config: dict) -> list[dict]:
    print(f"\n[2/7] Pré-filtrando candidatos Nouê pelo título/descrição...")
    palavras = config["palavras_noue"]
    candidatos = []
    nao_noue = []

    for v in videos:
        texto = v["titulo"] + " " + v["descricao"]
        encontradas = contem_alguma(texto, palavras)
        v["noue_prefiltro"] = encontradas
        if encontradas:
            candidatos.append(v)
            print(f"  ✅ Candidato: {v['titulo'][:60]} — ({', '.join(encontradas)})")
        else:
            nao_noue.append(v)

    if nao_noue:
        print(f"  ⏭  {len(nao_noue)} vídeo(s) ignorado(s) (sem menção à Nouê no título/descrição).")

    return candidatos, nao_noue


# ─── 3. Download dos vídeos ───────────────────────────────────────────────────

def baixar_video(v: dict, pasta_data: Path, config: dict) -> Path | None:
    video_id = v["id"]
    destino = pasta_data / f"{video_id}.%(ext)s"

    print(f"\n  Baixando: {v['titulo'][:60]}")

    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--format", "bestvideo[format_id!=download]+bestaudio/best[format_id!=download]",
        "-o", str(destino),
        "--no-warnings",
        "--quiet",
        "--progress",
        v["url"],
    ]

    result = subprocess.run(cmd)

    # Procura o arquivo baixado (a extensão pode variar)
    for f in pasta_data.iterdir():
        if f.stem == video_id:
            print(f"  Salvo: {f.name}")
            return f

    print(f"  [ERRO] Arquivo não encontrado após download: {video_id}")
    return None


# ─── 4 e 5. Transcrição + Análise ────────────────────────────────────────────

def transcrever_e_analisar(video_path: Path, config: dict) -> dict:
    from transcrever import transcrever, texto_completo

    print(f"  Transcrevendo...")
    try:
        segmentos = transcrever(str(video_path))
    except Exception as e:
        print(f"  [ERRO] Transcrição falhou: {e}")
        return {"segmentos": [], "texto": "", "noue_confirmado": False, "alertas": {}}

    texto = texto_completo(segmentos)

    # Confirma Nouê via transcrição
    mencoes_noue = contem_alguma(texto, config["palavras_noue"])
    noue_confirmado = len(mencoes_noue) >= config.get("noue_minimo_mencoes", 1)

    # Detecta alertas com timestamps
    alertas = {}
    for tipo, palavras in config["alertas"].items():
        trechos_alertados = []
        for seg in segmentos:
            encontradas = contem_alguma(seg["texto"], palavras)
            if encontradas:
                # Verifica se não é cupom aprovado pela marca
                if tipo == "cupom_desconto":
                    cupons_ok = [normalizar(c) for c in config.get("cupons_aprovados", [])]
                    if any(normalizar(c) in normalizar(seg["texto"]) for c in cupons_ok):
                        continue
                trechos_alertados.append({
                    "inicio": seg["inicio"],
                    "fim": seg["fim"],
                    "texto": seg["texto"],
                    "palavras": encontradas,
                })
        if trechos_alertados:
            alertas[tipo] = trechos_alertados

    return {
        "segmentos": segmentos,
        "texto": texto,
        "noue_confirmado": noue_confirmado,
        "mencoes_noue": mencoes_noue,
        "alertas": alertas,
    }


# ─── 6. Edição automática ─────────────────────────────────────────────────────

def editar_se_necessario(video_path: Path, analise: dict, config: dict) -> Path:
    from editar import cortar_trechos

    todos_segmentos_ruins = []
    for trechos in analise["alertas"].values():
        todos_segmentos_ruins.extend(trechos)

    if not todos_segmentos_ruins or not config["edicao"]["auto_corte"]:
        return video_path

    buffer = config["edicao"]["buffer_segundos"]
    print(f"  Cortando {len(todos_segmentos_ruins)} trecho(s) problemático(s)...")
    saida = cortar_trechos(str(video_path), todos_segmentos_ruins, buffer)
    return Path(saida)


# ─── 7. Relatório HTML ────────────────────────────────────────────────────────

LABELS_ALERTAS = {
    "carrinho_laranja": "Carrinho Laranja",
    "cupom_desconto": "Cupom/Código de Desconto",
}

def gerar_relatorio(
    data_conferencia: str,
    periodo: str,
    candidatos: list,
    nao_noue: list,
    pasta_relatorios: Path,
) -> Path:
    cards_html = ""

    for v in candidatos:
        analise = v.get("analise", {})
        video_path = v.get("video_path")
        video_editado = v.get("video_editado")

        status_noue = "✅ CONFIRMADO" if analise.get("noue_confirmado") else "⚠️ NÃO IDENTIFICADO"
        cor_noue = "#22c55e" if analise.get("noue_confirmado") else "#f59e0b"

        alertas_html = ""
        for tipo, trechos in analise.get("alertas", {}).items():
            label = LABELS_ALERTAS.get(tipo, tipo)
            itens = "".join(
                f"<li><code>[{t['inicio']:.1f}s–{t['fim']:.1f}s]</code> {t['texto']}</li>"
                for t in trechos
            )
            alertas_html += f"""
            <div class="alerta">
                <span class="alerta-label">🔴 {label}</span>
                <ul>{itens}</ul>
            </div>"""

        if not alertas_html:
            alertas_html = '<p style="color:#22c55e">✅ Nenhum alerta de compliance detectado.</p>'

        segmentos_html = ""
        for seg in analise.get("segmentos", []):
            segmentos_html += f"<span class='ts'>[{seg['inicio']:.1f}s]</span> {seg['texto']}<br>"

        link_original = f'<a href="{video_path}" target="_blank">📁 Original</a>' if video_path else ""
        link_editado = f'<a href="{video_editado}" target="_blank" style="color:#22c55e">✂️ Editado</a>' if video_editado and str(video_editado) != str(video_path) else ""

        data_fmt = v.get("data", "")
        if len(data_fmt) == 8:
            data_fmt = f"{data_fmt[6:8]}/{data_fmt[4:6]}/{data_fmt[:4]}"

        cards_html += f"""
        <div class="card">
            <div class="card-header">
                {"<img class='thumb' src='" + v['thumbnail'] + "' onerror=\"this.style.display='none'\">" if v.get('thumbnail') else ""}
                <div class="card-info">
                    <h3>{v['titulo'] or '(sem título)'}</h3>
                    <p class="meta">📅 {data_fmt} &nbsp;|&nbsp; ⏱ {int(v.get('duracao', 0))}s</p>
                    <p style="color:{cor_noue};font-weight:600">{status_noue}</p>
                    <p>{link_original} &nbsp; {link_editado}</p>
                </div>
            </div>
            <div class="alertas-box">{alertas_html}</div>
            <details>
                <summary>Transcrição completa</summary>
                <div class="transcricao">{segmentos_html or '<em>Transcrição não disponível.</em>'}</div>
            </details>
        </div>"""

    # Vídeos ignorados
    ignorados_html = ""
    for v in nao_noue:
        ignorados_html += f"<li>{v['titulo'] or v['id']} <small>({v.get('data','')})</small></li>"

    html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<title>Conferência TikTok — {data_conferencia}</title>
<style>
  body {{ font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 20px; }}
  h1 {{ color: #f8fafc; margin-bottom: 4px; }}
  .meta-geral {{ color: #94a3b8; margin-bottom: 32px; font-size: 14px; }}
  .card {{ background: #1e293b; border-radius: 12px; padding: 20px; margin-bottom: 20px; border: 1px solid #334155; }}
  .card-header {{ display: flex; gap: 16px; margin-bottom: 16px; }}
  .thumb {{ width: 120px; height: 80px; object-fit: cover; border-radius: 8px; flex-shrink: 0; }}
  .card-info h3 {{ margin: 0 0 6px; font-size: 16px; }}
  .meta {{ color: #64748b; font-size: 13px; margin: 0 0 6px; }}
  .alertas-box {{ margin: 12px 0; }}
  .alerta {{ background: #450a0a; border-left: 4px solid #ef4444; padding: 10px 14px; border-radius: 6px; margin-bottom: 8px; }}
  .alerta-label {{ font-weight: 700; color: #fca5a5; }}
  .alerta ul {{ margin: 6px 0 0; padding-left: 18px; color: #fecaca; font-size: 13px; }}
  .alerta code {{ background: #7f1d1d; padding: 1px 5px; border-radius: 3px; font-size: 12px; }}
  details summary {{ cursor: pointer; color: #7dd3fc; font-size: 13px; margin-top: 10px; }}
  .transcricao {{ background: #0f172a; padding: 12px; border-radius: 6px; font-size: 12px; line-height: 1.8; margin-top: 8px; max-height: 200px; overflow-y: auto; }}
  .ts {{ color: #475569; font-size: 11px; }}
  .ignorados {{ background: #1e293b; border-radius: 8px; padding: 16px; margin-top: 24px; border: 1px solid #334155; }}
  .ignorados h2 {{ color: #94a3b8; font-size: 14px; margin: 0 0 8px; }}
  .ignorados li {{ color: #64748b; font-size: 13px; }}
  a {{ color: #7dd3fc; }}
  h2.secao {{ color: #7dd3fc; margin: 32px 0 16px; border-bottom: 1px solid #334155; padding-bottom: 8px; }}
</style>
</head>
<body>
<h1>📋 Conferência TikTok — @pinkrecomenda</h1>
<p class="meta-geral">Gerado em {data_conferencia} &nbsp;|&nbsp; Período: {periodo} &nbsp;|&nbsp; {len(candidatos)} vídeo(s) Nouê identificado(s)</p>

<h2 class="secao">Vídeos Nouê Cosméticos ({len(candidatos)})</h2>
{cards_html or '<p style="color:#64748b">Nenhum vídeo Nouê encontrado no período.</p>'}

{"<div class='ignorados'><h2>Vídeos ignorados (sem menção à Nouê) — " + str(len(nao_noue)) + "</h2><ul>" + ignorados_html + "</ul></div>" if nao_noue else ""}
</body>
</html>"""

    relatorio_path = pasta_relatorios / f"{data_conferencia}.html"
    relatorio_path.write_text(html, encoding="utf-8")
    return relatorio_path


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    config = carregar_config()
    hoje = datetime.now().strftime("%Y-%m-%d")
    data_inicio = (datetime.now() - timedelta(days=config["dias_retroativos"])).strftime("%d/%m/%Y")
    data_fim = datetime.now().strftime("%d/%m/%Y")
    periodo = f"{data_inicio} a {data_fim}"

    pasta_videos = BASE / config["pasta_videos"] / hoje
    pasta_relatorios = BASE / config["pasta_relatorios"]
    pasta_videos.mkdir(parents=True, exist_ok=True)
    pasta_relatorios.mkdir(parents=True, exist_ok=True)

    print(f"\n{'='*60}")
    print(f"  CONFERÊNCIA SEMANAL — {hoje}")
    print(f"  Período: {periodo}")
    print(f"{'='*60}")

    # 1. Listar
    todos_videos = listar_videos(config)
    if not todos_videos:
        print("\n[!] Nenhum vídeo encontrado. Encerrando.")
        _salvar_resumo(pasta_relatorios, hoje, 0, 0, [])
        return

    # 2. Pré-filtrar
    candidatos, nao_noue = prefiltrar_noue(todos_videos, config)

    print(f"\n[3-6/7] Processando {len(candidatos)} candidato(s)...")

    for v in candidatos:
        print(f"\n  --- {v['titulo'][:60]} ---")

        # 3. Download
        video_path = baixar_video(v, pasta_videos, config)
        v["video_path"] = video_path

        if not video_path:
            v["analise"] = {}
            v["video_editado"] = None
            time.sleep(config["sleep_entre_downloads"])
            continue

        # 4+5. Transcrição + análise
        analise = transcrever_e_analisar(video_path, config)
        v["analise"] = analise

        noue_str = "✅ CONFIRMADO" if analise["noue_confirmado"] else "⚠️ NÃO IDENTIFICADO"
        print(f"  Nouê: {noue_str}")

        if analise["alertas"]:
            for tipo, trechos in analise["alertas"].items():
                print(f"  🔴 ALERTA — {LABELS_ALERTAS.get(tipo, tipo)}: {len(trechos)} trecho(s)")

        # 6. Edição automática
        video_editado = editar_se_necessario(video_path, analise, config)
        v["video_editado"] = video_editado

        time.sleep(config["sleep_entre_downloads"])

    # 7. Relatório HTML
    print(f"\n[7/7] Gerando relatório HTML...")
    relatorio = gerar_relatorio(hoje, periodo, candidatos, nao_noue, pasta_relatorios)
    print(f"  Relatório: {relatorio}")

    # Resumo para Claude Code
    total_alertas = sum(1 for v in candidatos if v.get("analise", {}).get("alertas"))
    _salvar_resumo(pasta_relatorios, hoje, len(candidatos), total_alertas, candidatos)

    # Abre no navegador
    os.startfile(str(relatorio))

    print(f"\n{'='*60}")
    print(f"  CONCLUÍDO — {len(candidatos)} vídeos Nouê | {total_alertas} com alertas")
    print(f"{'='*60}\n")


def _salvar_resumo(pasta: Path, data: str, total_noue: int, total_alertas: int, candidatos: list):
    linhas = [
        f"Conferência: {data}",
        f"Vídeos Nouê encontrados: {total_noue}",
        f"Vídeos com alertas de compliance: {total_alertas}",
    ]
    if candidatos:
        linhas.append("\nDetalhes:")
        for v in candidatos:
            analise = v.get("analise", {})
            alertas = list(analise.get("alertas", {}).keys())
            noue = "✅" if analise.get("noue_confirmado") else "⚠️"
            alerta_str = f" | ALERTAS: {', '.join(LABELS_ALERTAS.get(a, a) for a in alertas)}" if alertas else ""
            linhas.append(f"  {noue} {v['titulo'][:70]}{alerta_str}")

    (pasta / "ultimo_resumo.txt").write_text("\n".join(linhas), encoding="utf-8")


def analisar_url_unico(url: str, config: dict, pasta_destino: Path, callback=None) -> dict:
    """
    Analisa um único vídeo dado sua URL.
    callback(msg: str) é chamado com mensagens de progresso.
    Retorna dict com todos os dados do vídeo + análise.
    """
    def log(msg):
        if callback:
            callback(msg)
        else:
            print(msg)

    log("Obtendo informações do vídeo...")
    cmd = [sys.executable, "-m", "yt_dlp", "--dump-json", "--no-warnings", url]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")

    if result.returncode != 0 or not result.stdout.strip():
        raise ValueError(f"Não foi possível obter informações do vídeo. Verifique a URL.")

    dados = json.loads(result.stdout.strip().split("\n")[0])
    video_id = dados.get("id", "manual")

    v = {
        "id": video_id,
        "url": url,
        "titulo": dados.get("title", ""),
        "descricao": dados.get("description", "") or "",
        "data": dados.get("upload_date", ""),
        "thumbnail": dados.get("thumbnail", ""),
        "duracao": dados.get("duration", 0),
        "noue_prefiltro": [],
    }

    log(f"Baixando: {v['titulo'][:60] or url}")
    pasta_destino.mkdir(parents=True, exist_ok=True)
    video_path = baixar_video(v, pasta_destino, config)

    if not video_path:
        raise ValueError("Falha no download do vídeo.")

    log("Transcrevendo áudio (pode levar 1–2 min)...")
    analise = transcrever_e_analisar(video_path, config)
    v["analise"] = analise
    v["video_path"] = str(video_path)

    noue_str = "✅ Nouê CONFIRMADO" if analise.get("noue_confirmado") else "⚠️ Nouê não identificado no áudio"
    log(noue_str)

    if analise.get("alertas"):
        for tipo, trechos in analise["alertas"].items():
            log(f"🔴 ALERTA — {LABELS_ALERTAS.get(tipo, tipo)}: {len(trechos)} trecho(s)")
        log("Editando automaticamente...")
        video_editado = editar_se_necessario(video_path, analise, config)
        v["video_editado"] = str(video_editado)
        if str(video_editado) != str(video_path):
            log("✂️ Vídeo editado salvo com sucesso.")
    else:
        log("✅ Nenhum alerta detectado.")
        v["video_editado"] = str(video_path)

    return v


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    main()
