import subprocess
import os
import tempfile


def cortar_trechos(video_path: str, segmentos_ruins: list[dict], buffer: float = 2.0) -> str:
    """
    Remove os segmentos problemáticos do vídeo usando ffmpeg concat.
    segmentos_ruins: lista de {"inicio": float, "fim": float}
    Retorna caminho do vídeo editado (sufixo _editado.mp4).
    """
    if not segmentos_ruins:
        return video_path

    duracao = _duracao_video(video_path)
    if duracao is None:
        print("  [editar] Não foi possível obter duração do vídeo.")
        return video_path

    # Constrói lista de segmentos a MANTER (inverso dos ruins + buffer)
    ruins_com_buffer = []
    for s in segmentos_ruins:
        inicio = max(0.0, s["inicio"] - buffer)
        fim = min(duracao, s["fim"] + buffer)
        ruins_com_buffer.append((inicio, fim))

    ruins_com_buffer = _mesclar_intervalos(ruins_com_buffer)
    manter = _inverter_intervalos(ruins_com_buffer, duracao)

    if not manter:
        print("  [editar] Todos os segmentos foram removidos — vídeo inteiro problemático.")
        return video_path

    # Cria arquivo de lista temporário para ffmpeg concat
    lista_temp = tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8")
    partes = []

    for i, (t_ini, t_fim) in enumerate(manter):
        duracao_parte = t_fim - t_ini
        if duracao_parte < 0.5:
            continue
        parte_path = video_path + f".parte{i}.mp4"
        partes.append(parte_path)
        _cortar_trecho(video_path, t_ini, duracao_parte, parte_path)
        lista_temp.write(f"file '{parte_path}'\n")

    lista_temp.close()

    saida = video_path.replace(".mp4", "_editado.mp4")
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", lista_temp.name,
        "-c", "copy",
        saida
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)

    # Limpeza dos temporários
    os.unlink(lista_temp.name)
    for p in partes:
        if os.path.exists(p):
            os.unlink(p)

    if result.returncode != 0:
        print(f"  [editar] Erro no ffmpeg: {result.stderr[-500:]}")
        return video_path

    print(f"  [editar] Vídeo editado salvo: {os.path.basename(saida)}")
    return saida


def _cortar_trecho(video: str, inicio: float, duracao: float, saida: str):
    subprocess.run([
        "ffmpeg", "-y",
        "-ss", str(inicio),
        "-i", video,
        "-t", str(duracao),
        "-c", "copy",
        "-avoid_negative_ts", "1",
        saida
    ], capture_output=True)


def _duracao_video(video: str) -> float | None:
    result = subprocess.run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        video
    ], capture_output=True, text=True)
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def _mesclar_intervalos(intervalos: list[tuple]) -> list[tuple]:
    if not intervalos:
        return []
    intervalos.sort()
    merged = [intervalos[0]]
    for inicio, fim in intervalos[1:]:
        if inicio <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], fim))
        else:
            merged.append((inicio, fim))
    return merged


def _inverter_intervalos(ruins: list[tuple], duracao: float) -> list[tuple]:
    manter = []
    cursor = 0.0
    for inicio, fim in ruins:
        if cursor < inicio:
            manter.append((cursor, inicio))
        cursor = fim
    if cursor < duracao:
        manter.append((cursor, duracao))
    return manter
