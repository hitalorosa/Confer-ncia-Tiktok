import sys
import io
import os

from faster_whisper import WhisperModel

_model = None

def carregar_modelo():
    global _model
    if _model is None:
        _model = WhisperModel("small", device="cpu", compute_type="int8")
    return _model

def transcrever(caminho_video: str) -> list[dict]:
    """
    Transcreve o vídeo e retorna lista de segmentos:
    [{"inicio": 10.5, "fim": 14.2, "texto": "carrinho laranja aqui"}, ...]
    Salva também arquivo .txt ao lado do vídeo.
    """
    model = carregar_modelo()
    segments, info = model.transcribe(caminho_video, language="pt", beam_size=5)

    resultado = []
    linhas_txt = [f"Idioma: {info.language} | Duração: {info.duration:.1f}s\n"]

    for seg in segments:
        item = {
            "inicio": round(seg.start, 1),
            "fim": round(seg.end, 1),
            "texto": seg.text.strip(),
        }
        resultado.append(item)
        linhas_txt.append(f"[{seg.start:.1f}s] {seg.text.strip()}")

    txt_path = caminho_video + ".txt"
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas_txt))

    return resultado


def texto_completo(segmentos: list[dict]) -> str:
    return " ".join(s["texto"] for s in segmentos).lower()


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    if len(sys.argv) < 2:
        print("Uso: python transcrever.py <video.mp4>")
        sys.exit(1)
    segs = transcrever(sys.argv[1])
    for s in segs:
        print(f"[{s['inicio']:.1f}s-{s['fim']:.1f}s] {s['texto']}")
