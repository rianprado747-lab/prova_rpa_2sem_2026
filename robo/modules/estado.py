import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Optional

from config import settings

_LOCK_ESTADO = threading.Lock()


def _caminho_estado() -> Path:
    """Retorna o caminho completo do arquivo robo/estado/estado.json."""
    settings.DIR_ESTADO.mkdir(parents=True, exist_ok=True)
    return settings.DIR_ESTADO / "estado.json"


def _ler_arquivo_estado(caminho: Path) -> dict[str, dict[str, Any]]:
    """Lê o JSON de estado de forma resiliente."""
    if not caminho.exists():
        return {}
    try:
        conteudo = caminho.read_text(encoding="utf-8")
        dados = json.loads(conteudo)
        return dados if isinstance(dados, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _salvar_atomico(caminho: Path, dados: dict[str, dict[str, Any]]) -> None:
    """Grava o JSON via arquivo temporário + os.replace para evitar corrupção."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=str(caminho.parent),
        prefix=".estado_",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arquivo_tmp:
            json.dump(dados, arquivo_tmp, ensure_ascii=False, indent=2)
        os.replace(tmp_path, caminho)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def obter_item_estado(etapa: str, chave: str) -> Optional[dict[str, Any]]:
    """Retorna o registro salvo para (etapa, chave) ou None se ainda não existir."""
    with _LOCK_ESTADO:
        estado = _ler_arquivo_estado(_caminho_estado())
        etapa_dados = estado.get(etapa, {})
        item = etapa_dados.get(chave)
        return dict(item) if isinstance(item, dict) else None


def registrar_item_estado(etapa: str, chave: str, registro: dict[str, Any]) -> None:
    """Persiste imediatamente um item concluído em robo/estado/estado.json."""
    with _LOCK_ESTADO:
        caminho = _caminho_estado()
        estado = _ler_arquivo_estado(caminho)
        if etapa not in estado or not isinstance(estado[etapa], dict):
            estado[etapa] = {}
        estado[etapa][chave] = dict(registro)
        _salvar_atomico(caminho, estado)


def limpar_estado(logger: Optional[logging.Logger] = None) -> None:
    """Remove o arquivo estado.json antes de uma execução limpa (--limpar-estado)."""
    with _LOCK_ESTADO:
        caminho = _caminho_estado()
        if caminho.exists():
            caminho.unlink()
            if logger:
                logger.info(f"Estado anterior removido: {caminho}")
        elif logger:
            logger.info("Nenhum estado anterior encontrado para limpar.")