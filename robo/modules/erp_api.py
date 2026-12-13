import csv
import logging
from pathlib import Path
import queue
import threading
from typing import Any

import pandas as pd
import requests
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from config import settings
from modules.estado import obter_item_estado, registrar_item_estado


class ErroTransitorioERP(Exception):
    """Exceção para erros temporários da API (HTTP 503) elegíveis a retry."""


def _post_com_retry(
    payload: dict[str, Any],
    headers: dict[str, str],
    estado_tentativa: dict[str, int],
    logger: logging.Logger,
) -> requests.Response:
    """Envia POST ao ERP com retry exponencial apenas para HTTP 503 e falhas de rede."""

    @retry(
        reraise=True,
        stop=stop_after_attempt(max(1, settings.MAX_RETRIES)),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
        retry=retry_if_exception_type((ErroTransitorioERP, requests.RequestException)),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    def _executar_chamada() -> requests.Response:
        estado_tentativa["count"] += 1
        resposta = requests.post(
            settings.ERP_API_URL,
            json=payload,
            headers=headers,
            timeout=settings.TIMEOUT_SEGUNDOS,
        )
        if resposta.status_code == 503:
            raise ErroTransitorioERP(
                f"HTTP 503 (instabilidade temporária) para {payload['numero']}"
            )
        return resposta

    return _executar_chamada()


def processar_lancamento_fatura(
    fatura: dict[str, Any],
    headers: dict[str, str],
    logger: logging.Logger,
) -> dict[str, Any]:
    """Envia uma fatura para POST /api/erp/lancamentos e interpreta o código HTTP."""
    numero = fatura["numero"]

    # 1. Idempotência: se já foi lançada em execução anterior, não faz POST
    salvo = obter_item_estado("erp", numero)
    if salvo and salvo.get("status") in {"LANCADO", "JA_LANCADO"}:
        logger.info(
            f"Fatura {numero} já consta em estado.json -> JA_LANCADO (tentativas=0, sem POST)."
        )
        return {
            "numero": numero,
            "status": "JA_LANCADO",
            "id_erp": salvo.get("id_erp", ""),
            "tentativas": 0,
        }

    payload = {
        "numero": numero,
        "documento": fatura["documento"],
        "vencimento": fatura["vencimento"],
        "valor_brl": round(float(fatura["valor_brl"]), 2),
    }
    estado_tentativa = {"count": 0}

    try:
        resp = _post_com_retry(payload, headers, estado_tentativa, logger)
        tentativas = estado_tentativa["count"]

        try:
            corpo = resp.json()
        except ValueError:
            corpo = {}

        if resp.status_code == 201:
            id_erp = str(corpo.get("id_erp") or corpo.get("id") or "")
            logger.info(
                f"Fatura {numero} lançada com sucesso (HTTP 201 | id_erp={id_erp} | tentativas={tentativas})."
            )
            return {
                "numero": numero,
                "status": "LANCADO",
                "id_erp": id_erp,
                "tentativas": tentativas,
            }
            # 2. Grava incrementalmente no estado.json assim que o item conclui
            registrar_item_estado("erp", numero, resultado)
            return resultado

        if resp.status_code == 409:
            id_erp = str(corpo.get("id_erp") or corpo.get("id") or "")
            logger.warning(
                f"Fatura {numero} já lançada anteriormente (HTTP 409 | tentativas={tentativas})."
            )
            return {
                "numero": numero,
                "status": "JA_LANCADO",
                "id_erp": id_erp,
                "tentativas": tentativas,
            }
            registrar_item_estado("erp", numero, resultado)
            return resultado

        logger.error(
            f"Erro definitivo ao lançar fatura {numero}: HTTP {resp.status_code} (tentativas={tentativas})."
        )
        return {
            "numero": numero,
            "status": "FALHA",
            "id_erp": "",
            "tentativas": tentativas,
        }

    except (ErroTransitorioERP, requests.RequestException) as erro:
        tentativas = estado_tentativa["count"]
        logger.error(
            f"Falha após {tentativas} tentativa(s) ao lançar fatura {numero}: {erro}"
        )
        return {
            "numero": numero,
            "status": "FALHA",
            "id_erp": "",
            "tentativas": tentativas,
        }


def executar_erp_api(logger: logging.Logger) -> list[dict[str, Any]]:
    """Lê a aba 'faturas' de relatorio_faturas.xlsx e lança na API com fila e workers."""
    caminho_excel = settings.DIR_SAIDA / "relatorio_faturas.xlsx"
    if not caminho_excel.exists():
        raise FileNotFoundError(
            f"Relatório {caminho_excel} não encontrado. Execute o comando 'faturas' antes."
        )

    df_faturas = pd.read_excel(caminho_excel, sheet_name="faturas", dtype=str)
    faturas = df_faturas.to_dict(orient="records")

    headers = {
        "Authorization": f"Bearer {settings.ERP_API_TOKEN}",
        "User-Agent": f"{settings.BOT_NAME}/1.0 (RA {settings.RA})",
        "Content-Type": "application/json",
    }

    fila: queue.Queue[dict[str, Any]] = queue.Queue()
    for item in faturas:
        fila.put(item)

    resultados: list[dict[str, Any]] = []
    lock_resultados = threading.Lock()
    num_workers = max(2, settings.ERP_WORKERS)

    logger.info(
        f"Iniciando envio de {len(faturas)} faturas ao ERP com {num_workers} threads workers."
    )

    def worker() -> None:
        while True:
            try:
                fatura_item = fila.get_nowait()
            except queue.Empty:
                break

            try:
                resultado = processar_lancamento_fatura(fatura_item, headers, logger)
                with lock_resultados:
                    resultados.append(resultado)
            finally:
                fila.task_done()

    threads: list[threading.Thread] = []
    for idx in range(num_workers):
        t = threading.Thread(
            target=worker,
            name=f"ERPWorker-{idx + 1}",
            daemon=True,
        )
        t.start()
        threads.append(t)

    fila.join()
    for t in threads:
        t.join()

    resultados.sort(key=lambda r: r["numero"])

    caminho_saida: Path = settings.DIR_SAIDA / "lancamentos_erp.csv"
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)

    colunas = ["numero", "status", "id_erp", "tentativas"]
    with caminho_saida.open(mode="w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.DictWriter(
            arquivo,
            fieldnames=colunas,
            delimiter=",",
            lineterminator="\n",
        )
        escritor.writeheader()
        escritor.writerows(resultados)

    logger.info(
        f"Lançamentos ERP concluídos: {len(resultados)} registros salvos em {caminho_saida}."
    )
    return resultados